from __future__ import annotations

from pathlib import Path

from core.runtime_settings import RuntimeSettingsError
from tools.runtime_manager import RuntimeManager
from tools.runtime_models import (
    STATE_HEALTHY,
    STATE_STOPPED,
    CommandResult,
    ComponentStatus,
    PreflightResult,
    RuntimeStatus,
)


def preflight_ok() -> PreflightResult:
    res = PreflightResult()
    res.add("ok", True, "siap")
    return res


def preflight_error(name="cek", detail="rusak") -> PreflightResult:
    res = PreflightResult()
    res.add(name, False, detail)
    return res


class FakeNative:
    kind = "native"
    label = "Native"
    health_url = "http://127.0.0.1:8000/v1/health"

    def __init__(
        self,
        *,
        running=False,
        preflight_result=None,
        start_result=None,
        stop_result=None,
    ):
        self.running = running
        self.preflight_result = preflight_result or preflight_ok()
        self.start_result = start_result or CommandResult.success("native started")
        self.stop_result = stop_result or CommandResult.success("native stopped")
        self.calls: list = []
        self.preflight_kwargs: list[dict] = []
        self.warnings: list[str] = []
        self.stale_warnings: list[str] = []

    def cleanup_stale_pid_entries(self):
        return list(self.stale_warnings)

    def detect_state(self):
        return self.running, list(self.warnings)

    def is_running(self, component=None):
        if component is None:
            return self.running
        return self.running

    def preflight(self, *, port_managed_by_other=False):
        self.preflight_kwargs.append({"port_managed_by_other": port_managed_by_other})
        return self.preflight_result

    def start(self):
        self.calls.append("start")
        if self.start_result.ok:
            self.running = True
        return self.start_result

    def stop(self):
        self.calls.append("stop")
        if self.stop_result.ok:
            self.running = False
        return self.stop_result

    def status(self):
        state = STATE_HEALTHY if self.running else STATE_STOPPED
        return RuntimeStatus(
            kind="native",
            overall=state,
            components=[
                ComponentStatus("bridge", "API Server", state=state),
                ComponentStatus("bot", "Bot Discord", state=state),
            ],
            health_ok=self.running,
            health_detail="OK" if self.running else "bridge tidak berjalan",
        )

    def logs(self, component="bridge", tail=200):
        self.calls.append(("logs", component))
        return f"native log {component}\n"

    def restart_component(self, idx):
        self.calls.append(("restart_component", idx))
        return CommandResult.success("native restart")

    def poll(self):
        return []

    def drain_events(self):
        return []

    def drain_lines(self, max_per_component=200):
        return {}


class FakeDocker:
    kind = "docker"
    label = "Docker"
    health_url = "http://127.0.0.1:8000/v1/health"

    def __init__(
        self,
        *,
        available=True,
        running=False,
        preflight_result=None,
        start_result=None,
        stop_result=None,
        detail="Docker daemon aktif",
    ):
        self.available = available
        self.running = running
        self.preflight_result = preflight_result or preflight_ok()
        self.start_result = start_result or CommandResult.success("docker started")
        self.stop_result = stop_result or CommandResult.success("docker stopped")
        self.detail = detail
        self.calls: list = []
        self.preflight_kwargs: list[dict] = []

    def detect_state(self):
        return self.available, self.running, self.detail

    def preflight(self, *, port_managed_by_other=False):
        self.preflight_kwargs.append({"port_managed_by_other": port_managed_by_other})
        return self.preflight_result

    def start(self):
        self.calls.append("start")
        if self.start_result.ok:
            self.running = True
        return self.start_result

    def stop(self):
        self.calls.append("stop")
        if self.stop_result.ok:
            self.running = False
        return self.stop_result

    def restart(self, service):
        self.calls.append(("restart", service))
        return CommandResult.success("docker restart")

    def status(self):
        state = STATE_HEALTHY if self.running else STATE_STOPPED
        return RuntimeStatus(
            kind="docker",
            overall=state,
            components=[
                ComponentStatus("bridge", "API Server", state=state),
                ComponentStatus("bot", "Bot Discord", state=state),
            ],
            health_ok=self.running,
            health_detail="OK" if self.running else "bridge tidak berjalan",
        )

    def logs(self, component="bridge", tail=200):
        self.calls.append(("logs", component))
        return f"docker log {component}\n"


def make_manager(tmp_path: Path, native=None, docker=None, *, port_open=False, mode_box=None):
    native = native or FakeNative()
    docker = docker or FakeDocker()
    box = mode_box if mode_box is not None else {"mode": "native"}
    manager = RuntimeManager(
        base_dir=tmp_path,
        bridge_dir=tmp_path / "bridge",
        health_url="http://127.0.0.1:8000/v1/health",
        native_runtime=native,
        docker_runtime=docker,
        mode_getter=lambda: box["mode"],
        mode_setter=lambda value: box.__setitem__("mode", value) or value,
        port_checker=lambda: port_open,
        stop_poll_interval=0.001,
        stop_verify_timeout=0.05,
    )
    return manager, native, docker, box


def test_detect_konflik_native_docker_dan_port(tmp_path, monkeypatch):
    manager, native, docker, _box = make_manager(
        tmp_path, FakeNative(running=True), FakeDocker(available=True, running=True)
    )
    report = manager.detect()
    assert report.native_running and report.docker_running
    assert any("bersamaan" in c for c in report.conflicts)
    assert report.active_kind is None
    assert manager.last_active_kind() is None

    manager2, _n, _d, _b = make_manager(
        tmp_path, FakeNative(running=False), FakeDocker(available=False, running=False), port_open=True
    )
    monkeypatch.setattr("tools.runtime_manager.find_listening_pid", lambda port: 9999)
    report2 = manager2.detect()
    assert any("9999" in c for c in report2.conflicts)
    assert report2.port_8000_owner == "PID 9999"

    box = {"mode": "docker"}
    manager3, _n, _d, _b = make_manager(
        tmp_path,
        FakeNative(running=False),
        FakeDocker(available=False, running=False, detail="daemon mati"),
        mode_box=box,
    )
    report3 = manager3.detect()
    assert any("Docker tidak tersedia: daemon mati" in w for w in report3.warnings)


def test_detect_membersihkan_stale_pid_dan_melaporkan_warning(tmp_path):
    native = FakeNative()
    native.stale_warnings = ["PID basi dibersihkan: bridge=123"]
    native.warnings = ["Proses native bot PID 456 berjalan di luar GUI"]
    manager, _n, _d, _b = make_manager(tmp_path, native, FakeDocker())
    report = manager.detect()
    assert any("PID basi" in w for w in report.warnings)
    assert any("di luar GUI" in w for w in report.warnings)


def test_preflight_meneruskan_port_managed_by_other(tmp_path):
    manager, native, docker, _box = make_manager(
        tmp_path, FakeNative(running=False), FakeDocker(available=True, running=True)
    )
    res = manager.preflight("native")
    assert res.ok
    assert native.preflight_kwargs[-1]["port_managed_by_other"] is True
    assert docker.preflight_kwargs == []

    res2 = manager.preflight("docker")
    assert docker.preflight_kwargs[-1]["port_managed_by_other"] is False


def test_apply_switch_native_ke_docker_berurutan(tmp_path):
    order: list[str] = []

    class OrderedNative(FakeNative):
        def stop(self):
            order.append("native.stop")
            return super().stop()

    class OrderedDocker(FakeDocker):
        def start(self):
            order.append("docker.start")
            return super().start()

    manager, native, docker, box = make_manager(
        tmp_path, OrderedNative(running=True), OrderedDocker(running=False)
    )
    result = manager.apply_and_restart("docker")
    assert result.ok
    assert order == ["native.stop", "docker.start"]
    assert box["mode"] == "docker"
    assert manager.last_active_kind() == "docker"
    assert native.running is False
    assert docker.running is True


def test_apply_preflight_gagal_tidak_menyentuh_runtime(tmp_path):
    box = {"mode": "native"}
    manager, native, docker, _box = make_manager(
        tmp_path,
        FakeNative(running=True),
        FakeDocker(running=False, preflight_result=preflight_error("Port 8000", "bentrok")),
        mode_box=box,
    )
    result = manager.apply_and_restart("docker")
    assert not result.ok
    assert "Preflight gagal" in result.message
    assert "bentrok" in result.message
    assert native.calls == []
    assert docker.calls == []
    assert box["mode"] == "native"


def test_apply_stop_gagal_tidak_menjalankan_target(tmp_path):
    box = {"mode": "native"}
    manager, native, docker, _box = make_manager(
        tmp_path,
        FakeNative(running=True, stop_result=CommandResult.failure("native gagal stop")),
        FakeDocker(running=False),
        mode_box=box,
    )
    result = manager.apply_and_restart("docker")
    assert not result.ok
    assert "Gagal menghentikan runtime lama" in result.message
    assert "native gagal stop" in result.message
    assert docker.calls == []
    assert box["mode"] == "native"


def test_apply_start_target_gagal_rollback_ke_native(tmp_path):
    box = {"mode": "native"}
    native = FakeNative(running=True)
    docker = FakeDocker(
        running=False, start_result=CommandResult.failure("compose up gagal")
    )
    manager, _n, _d, _b = make_manager(tmp_path, native, docker, mode_box=box)
    result = manager.apply_and_restart("docker")
    assert not result.ok
    assert "Rollback ke Native" in result.message
    assert box["mode"] == "native"
    assert native.running is True
    assert manager.last_active_kind() == "native"
    assert "stop" in native.calls and "start" in native.calls


def test_apply_rollback_gagal_melaporkan_jelas(tmp_path):
    box = {"mode": "native"}
    native = FakeNative(
        running=True, start_result=CommandResult.failure("native rollback gagal")
    )
    docker = FakeDocker(
        running=False, start_result=CommandResult.failure("compose up gagal")
    )
    manager, _n, _d, _b = make_manager(tmp_path, native, docker, mode_box=box)
    result = manager.apply_and_restart("docker")
    assert not result.ok
    assert "Rollback ke Native gagal" in result.message
    assert "native rollback gagal" in result.message
    assert box["mode"] == "native"
    assert manager.last_active_kind() is None


def test_start_runtime_menolak_runtime_lain_dan_menyimpan_mode(tmp_path):
    box = {"mode": "native"}
    manager, native, docker, _box = make_manager(
        tmp_path,
        FakeNative(running=False),
        FakeDocker(available=True, running=True),
        mode_box=box,
    )
    res = manager.start_runtime("native")
    assert not res.ok
    assert "Docker" in res.message
    assert native.calls == []

    native2 = FakeNative(running=False)
    docker2 = FakeDocker(available=True, running=False)
    manager2, _n, _d, box2 = make_manager(
        tmp_path, native2, docker2, mode_box={"mode": "docker"}
    )
    res2 = manager2.start_runtime("native")
    assert res2.ok
    assert box2["mode"] == "native"
    assert manager2.last_active_kind() == "native"
    assert native2.calls == ["start"]

    res3 = manager2.start_runtime("native")
    assert res3.ok
    assert res3.data.get("already_running") is True


def test_stop_runtime_idle_dan_semua(tmp_path):
    manager, native, docker, box = make_manager(
        tmp_path, FakeNative(running=False), FakeDocker(running=False)
    )
    idle = manager.stop_runtime()
    assert idle.ok
    assert "Tidak ada" in idle.message
    assert native.calls == [] and docker.calls == []

    native.running = True
    docker.available = True
    docker.running = True
    stopped = manager.stop_runtime()
    assert stopped.ok
    assert "stop" in native.calls and "stop" in docker.calls
    assert manager.last_active_kind() is None
    assert box["mode"] == "native"


def test_stop_runtime_docker_tidak_tersedia(tmp_path):
    manager, _native, _docker, _box = make_manager(
        tmp_path, FakeNative(running=False), FakeDocker(available=False, running=False, detail="daemon mati")
    )
    res = manager.stop_runtime("docker")
    assert not res.ok
    assert "daemon mati" in res.message


def test_restart_component_memilih_runtime(tmp_path):
    manager, native, docker, _box = make_manager(
        tmp_path, FakeNative(running=True), FakeDocker(available=True, running=True)
    )
    res = manager.restart_component("bridge")
    assert res.ok
    assert ("restart_component", 0) in native.calls
    assert not any(isinstance(c, tuple) and c[0] == "restart" for c in docker.calls)

    native.running = False
    res2 = manager.restart_component("bot")
    assert res2.ok
    assert ("restart", "bot") in docker.calls

    assert not manager.restart_component("unknown").ok


def test_logs_status_dan_delegasi_poll(tmp_path):
    manager, native, docker, _box = make_manager(
        tmp_path, FakeNative(running=True), FakeDocker(available=True, running=False)
    )
    manager.detect()
    assert manager.logs("bridge") == "native log bridge\n"
    assert ("logs", "bridge") in native.calls

    manager.apply_and_restart("docker")
    assert manager.logs("bot") == "docker log bot\n"
    assert ("logs", "bot") in docker.calls
    assert manager.status().kind == "docker"
    assert manager.poll() == []
    assert manager.drain_native_lines() == {}


def test_manager_busy_selama_operasi_lock(tmp_path):
    manager, _native, _docker, _box = make_manager(tmp_path)
    assert not manager.is_busy()
    with manager._op_lock:
        assert manager.is_busy()
    assert not manager.is_busy()


def test_integrasi_manager_dengan_runtime_asli_switch_dan_stop(tmp_path, monkeypatch):
    import subprocess
    import sys
    import time

    from tools.runtime_manager import RuntimeManager
    from tools.runtime_models import STATE_HEALTHY, STATE_STARTING

    base = tmp_path
    bridge = base / "bridge"
    (bridge / "perchance_chat_api").mkdir(parents=True)
    (base / "main.py").write_text("", encoding="utf-8")
    (base / ".env").write_text("", encoding="utf-8")
    (bridge / ".env").write_text("", encoding="utf-8")
    compose = base / "docker-compose.yml"
    compose.write_text("services: {}\n", encoding="utf-8")

    class FakeProc:
        next_pid = 1000

        def __init__(self):
            FakeProc.next_pid += 1
            self.pid = FakeProc.next_pid
            self.returncode = None
            self.stdout = None

        def poll(self):
            return self.returncode

        def wait(self, timeout=None):
            return self.returncode

    procs: list[FakeProc] = []

    def fake_popen(*args, **kwargs):
        proc = FakeProc()
        procs.append(proc)
        return proc

    monkeypatch.setattr("tools.runtime_native.subprocess.Popen", fake_popen)
    monkeypatch.setattr(
        "tools.runtime_native.NativeRuntime._kill_process",
        lambda self, proc: setattr(proc, "returncode", -9),
    )
    monkeypatch.setattr(
        "tools.runtime_native.check_health",
        lambda url, token, timeout=2.5: (True, "OK", {}),
    )
    monkeypatch.setattr(
        "tools.runtime_docker.check_health",
        lambda url, token, timeout=2.5: (True, "OK", {}),
    )

    docker_state = {"running": False}
    docker_calls: list[list[str]] = []

    monkeypatch.setattr("tools.runtime_docker.DockerRuntime._docker_path", lambda self: "docker")

    def fake_run(args, **kwargs):
        argv = list(args)
        docker_calls.append(argv)
        if argv[-1] == "version":
            return subprocess.CompletedProcess(argv, 0, "Docker Compose v2\n", "")
        if argv[-1] == "info":
            return subprocess.CompletedProcess(argv, 0, "Server Version: 24\n", "")
        if "config" in argv:
            return subprocess.CompletedProcess(argv, 0, "", "")
        if "ps" in argv:
            if argv[-1] == "json" and docker_state["running"]:
                out = (
                    '{"Service":"bridge","State":"running","Health":"healthy","Name":"p-bridge"}\n'
                    '{"Service":"bot","State":"running","Name":"p-bot"}\n'
                )
            else:
                out = ""
            return subprocess.CompletedProcess(argv, 0, out, "")
        if "up" in argv:
            assert "-d" in argv and "--build" in argv
            docker_state["running"] = True
            return subprocess.CompletedProcess(argv, 0, "started\n", "")
        if "stop" in argv:
            docker_state["running"] = False
            return subprocess.CompletedProcess(argv, 0, "stopped\n", "")
        if "logs" in argv:
            return subprocess.CompletedProcess(argv, 0, "docker log\n", "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr("tools.runtime_docker.run_capture", fake_run)

    box = {"mode": "native"}
    manager = RuntimeManager(
        base_dir=base,
        bridge_dir=bridge,
        health_url="http://127.0.0.1:8000/v1/health",
        python_exe=sys.executable,
        bridge_startup_wait=1.0,
        docker_startup_wait=0.2,
        compose_file=compose,
        mode_getter=lambda: box["mode"],
        mode_setter=lambda value: box.__setitem__("mode", value) or value,
        port_checker=lambda: False,
        stop_poll_interval=0.01,
        stop_verify_timeout=0.2,
    )

    started = manager.apply_and_restart("native")
    assert started.ok
    assert box["mode"] == "native"
    assert manager.last_active_kind() == "native"
    assert manager.status("native").overall in (STATE_STARTING, STATE_HEALTHY)
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and len(procs) < 2:
        time.sleep(0.01)
    assert len(procs) == 2

    switched = manager.apply_and_restart("docker")
    assert switched.ok
    assert box["mode"] == "docker"
    assert manager.last_active_kind() == "docker"
    assert all(proc.returncode == -9 for proc in procs)
    status = manager.status()
    assert status.kind == "docker"
    assert status.overall == STATE_HEALTHY
    assert any("up" in c and "-d" in c and "--build" in c for c in docker_calls)

    stopped = manager.stop_all()
    assert stopped.ok
    assert docker_state["running"] is False
    assert manager.last_active_kind() is None
    assert all(
        "down" not in c and "-v" not in c and "--volumes" not in c
        for c in docker_calls
    )
    assert "docker log" in manager.logs("bridge", kind="docker").lower()


def test_apply_stop_timeout_tidak_menjalankan_target(tmp_path):
    box = {"mode": "native"}

    class StickyNative(FakeNative):
        def stop(self):
            self.calls.append("stop")
            return CommandResult.success("stop dikirim tetapi proses tidak mati")

    native = StickyNative(running=True)
    docker = FakeDocker(running=False)
    manager, _n, _d, _b = make_manager(tmp_path, native, docker, mode_box=box)
    result = manager.apply_and_restart("docker")
    assert not result.ok
    assert "masih berjalan setelah stop" in result.message
    assert "Runtime target tidak dijalankan" in result.message
    assert docker.calls == []
    assert native.running is True
    assert manager.last_active_kind() == "native"
    assert box["mode"] == "native"


def test_apply_konflik_port_setelah_stop_memblokir_target(tmp_path, monkeypatch):
    box = {"mode": "native"}
    port_state = {"open": False}

    class PortLeakingNative(FakeNative):
        def stop(self):
            self.calls.append("stop")
            self.running = False
            port_state["open"] = True
            return CommandResult.success("native stopped")

    manager, native, docker, _b = make_manager(
        tmp_path,
        PortLeakingNative(running=True),
        FakeDocker(running=False),
        mode_box=box,
    )
    manager._port_checker = lambda: port_state["open"]
    monkeypatch.setattr("tools.runtime_manager.find_listening_pid", lambda port: 9999)
    result = manager.apply_and_restart("docker")
    assert not result.ok
    assert "kondisi belum aman" in result.message
    assert "9999" in result.message
    assert "Runtime target tidak dijalankan" in result.message
    assert docker.calls == []
    assert native.running is False
    assert manager.last_active_kind() is None
    assert box["mode"] == "native"


def test_start_runtime_port_tak_dikenal_diblokir(tmp_path, monkeypatch):
    manager, native, docker, box = make_manager(
        tmp_path,
        FakeNative(
            running=False,
            preflight_result=preflight_error("Port 8000", "dipakai PID 7777"),
        ),
        FakeDocker(running=False),
        port_open=True,
    )
    monkeypatch.setattr("tools.runtime_manager.find_listening_pid", lambda port: 7777)
    result = manager.start_runtime("native")
    assert not result.ok
    assert "Preflight gagal" in result.message
    assert "7777" in result.message
    assert native.calls == []
    assert box["mode"] == "native"


def test_apply_rollback_dibatalkan_jika_target_masih_berjalan(tmp_path):
    box = {"mode": "native"}

    class PartialDocker(FakeDocker):
        def start(self):
            self.calls.append("start")
            self.running = True
            return CommandResult.failure("compose up gagal sebagian")

    native = FakeNative(running=True)
    docker = PartialDocker(running=False)
    manager, _n, _d, _b = make_manager(tmp_path, native, docker, mode_box=box)
    result = manager.apply_and_restart("docker")
    assert not result.ok
    assert "Rollback dibatalkan: Docker masih berjalan" in result.message
    assert "stop" in native.calls
    assert "start" not in native.calls
    assert native.running is False
    assert docker.running is True
    assert manager.last_active_kind() == "docker"
    assert box["mode"] == "native"


def test_stop_all_wait_timeout_saat_sibuk_gagal_eksplisit(tmp_path):
    manager, native, docker, _box = make_manager(
        tmp_path, FakeNative(running=True), FakeDocker(running=True)
    )
    with manager._op_lock:
        result = manager.stop_all(wait_timeout=0.01)
    assert not result.ok
    assert "masih berjalan" in result.message
    assert native.running is True and docker.running is True
    assert native.calls == [] and docker.calls == []

    stopped = manager.stop_all(wait_timeout=0.1)
    assert stopped.ok
    assert native.running is False and docker.running is False


def test_apply_save_mode_gagal_melaporkan_runtime_berjalan_tanpa_mode_tersimpan(tmp_path):
    box = {"mode": "native"}

    def failing_setter(value):
        raise RuntimeSettingsError("disk penuh")

    native = FakeNative(running=False)
    docker = FakeDocker(running=False)
    manager = RuntimeManager(
        base_dir=tmp_path,
        bridge_dir=tmp_path / "bridge",
        health_url="http://127.0.0.1:8000/v1/health",
        native_runtime=native,
        docker_runtime=docker,
        mode_getter=lambda: box["mode"],
        mode_setter=failing_setter,
        port_checker=lambda: False,
        stop_poll_interval=0.001,
        stop_verify_timeout=0.05,
    )
    result = manager.apply_and_restart("native")
    assert not result.ok
    assert "berjalan, tetapi mode gagal disimpan" in result.message
    assert native.running is True
    assert manager.last_active_kind() == "native"
    assert result.data.get("running") is True
    assert result.data.get("mode_saved") is False
    assert box["mode"] == "native"


def test_selected_mode_dan_active_runtime_tidak_tercampur(tmp_path):
    box = {"mode": "docker"}
    native = FakeNative(running=False)
    docker = FakeDocker(available=True, running=False)
    manager, _n, _d, _b = make_manager(
        tmp_path, native, docker, mode_box=box
    )
    assert manager.selected_mode() == "docker"
    assert manager.active_runtime_kind() is None
    manager.detect()
    assert manager.selected_mode() == "docker"
    assert manager.active_runtime_kind() is None

    native.running = True
    manager.detect()
    assert manager.selected_mode() == "docker"
    assert manager.active_runtime_kind() == "native"
    assert manager.last_active_kind() == "native"
