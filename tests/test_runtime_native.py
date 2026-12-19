from __future__ import annotations

import queue
import time
from pathlib import Path

from tools.runtime_models import (
    STATE_BRIDGE_UNAVAILABLE,
    STATE_CRASHED,
    STATE_ERROR,
    STATE_HEALTHY,
    STATE_RECOVERY,
    STATE_STARTING,
    STATE_STOPPED,
)
from tools.runtime_native import NativeRuntime


class FakeStream:
    def __init__(self, lines=None):
        self._lines = list(lines or [])
        self.closed = False

    def __iter__(self):
        return iter(self._lines)

    def close(self):
        self.closed = True


class FakeProc:
    def __init__(self, pid=1234, returncode=None, lines=None):
        self.pid = pid
        self.returncode = returncode
        self.stdout = FakeStream(lines)
        self.killed = False
        self.waited = False

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.waited = True
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9


def make_runtime(tmp_path: Path, **kwargs) -> NativeRuntime:
    base = tmp_path
    bridge = base / "bridge"
    (bridge / "perchance_chat_api").mkdir(parents=True, exist_ok=True)
    (base / "main.py").write_text("", encoding="utf-8")
    (bridge / "perchance_chat_api" / "main.py").write_text("", encoding="utf-8")
    (base / ".env").write_text("", encoding="utf-8")
    (bridge / ".env").write_text("", encoding="utf-8")
    defaults = dict(
        python_exe="python",
        base_dir=base,
        bridge_dir=bridge,
        health_url="http://127.0.0.1:8000/v1/health",
        health_token="token",
        startup_wait_seconds=0.1,
        port_checker=lambda: False,
        health_checker=lambda url, token, timeout: (True, "OK", {}),
    )
    defaults.update(kwargs)
    return NativeRuntime(**defaults)


def test_command_config_native_sesuai_existing(tmp_path):
    rt = make_runtime(tmp_path)
    bridge = rt.configs[0]
    bot = rt.configs[1]
    assert bridge["name"] == "bridge"
    assert bridge["cwd"] == tmp_path / "bridge"
    assert bridge["cmd"][:5] == ["python", "-u", "-m", "uvicorn", "perchance_chat_api.main:app"]
    assert "--port" in bridge["cmd"] and "8000" in bridge["cmd"]
    assert bot["name"] == "bot"
    assert bot["cwd"] == tmp_path
    assert bot["cmd"] == ["python", "-u", "main.py"]


def test_preflight_native_ok_dan_warning_env(tmp_path, monkeypatch):
    rt = make_runtime(tmp_path)
    (tmp_path / ".env").unlink()
    monkeypatch.setattr("tools.runtime_native.find_listening_pid", lambda port: None)
    res = rt.preflight()
    assert res.ok
    assert any(c.name == "Python" and c.ok for c in res.checks)
    assert any(c.name == "Port 8000" and c.ok for c in res.checks)
    assert any(c.name == ".env bot" and not c.ok and c.severity == "warning" for c in res.checks)


def test_preflight_native_port_conflict_dan_port_managed_other(tmp_path, monkeypatch):
    rt = make_runtime(tmp_path, port_checker=lambda: True)
    monkeypatch.setattr("tools.runtime_native.find_listening_pid", lambda port: 4321)
    res = rt.preflight()
    port_check = next(c for c in res.checks if c.name == "Port 8000")
    assert not res.ok
    assert not port_check.ok
    assert "4321" in port_check.detail

    res_other = rt.preflight(port_managed_by_other=True)
    port_other = next(c for c in res_other.checks if c.name == "Port 8000")
    assert res_other.ok
    assert port_other.ok
    assert "dihentikan" in port_other.detail


def test_start_component_menyimpan_pid_dan_gagal_start(tmp_path, monkeypatch):
    rt = make_runtime(tmp_path)
    proc = FakeProc(pid=777)
    monkeypatch.setattr("tools.runtime_native.subprocess.Popen", lambda *a, **k: proc)
    res = rt.start_component(0)
    assert res.ok
    assert rt.procs[0] is proc
    assert rt.states[0] == STATE_STARTING
    assert rt.pid_file.exists()
    assert "777" in rt.pid_file.read_text(encoding="utf-8")

    rt2 = make_runtime(tmp_path)
    monkeypatch.setattr(
        "tools.runtime_native.subprocess.Popen",
        lambda *a, **k: (_ for _ in ()).throw(OSError("boom")),
    )
    failed = rt2.start_component(1)
    assert not failed.ok
    assert rt2.states[1] == STATE_ERROR
    rt2.drain_lines()
    assert "ERROR STARTUP" in rt2.logs("bot")


def test_marker_ready_dan_logs_buffer(tmp_path):
    rt = make_runtime(tmp_path)
    rt.procs[0] = FakeProc(pid=10)
    rt._exit_handled[0] = False
    rt.states[0] = STATE_STARTING
    rt.queues[0].put("Uvicorn running on http://127.0.0.1:8000\n")
    rt.queues[1].put("baris bot\n")
    drained = rt.drain_lines()
    assert drained[0] == ["Uvicorn running on http://127.0.0.1:8000\n"]
    assert rt.states[0] == STATE_HEALTHY
    assert "Uvicorn" in rt.logs("bridge", tail=5)
    assert rt.logs(1) == "baris bot\n"


def test_exit_memicu_auto_restart_dan_batas_tiga(tmp_path):
    rt = make_runtime(tmp_path)
    rt._allow_auto_restart = True
    proc = FakeProc(pid=55, returncode=1)
    rt.procs[0] = proc
    rt._exit_handled[0] = False
    events = rt.poll()
    # Crash dengan auto-restart aktif masuk state recovery (bukan error).
    assert rt.states[0] == STATE_RECOVERY
    assert rt.procs[0] is None
    assert rt.restart_counts[0] == 1
    assert rt._pending_start_at[0] is not None
    assert any("auto-restart dalam 3" in msg for _lvl, msg in events)

    rt.restart_counts[0] = 3
    rt.last_restart[0] = time.monotonic()
    rt._pending_start_at[0] = None
    rt._exit_handled[0] = False
    rt.procs[0] = FakeProc(pid=56, returncode=2)
    events2 = rt.poll()
    assert any("batas auto-restart" in msg for _lvl, msg in events2)
    assert rt._pending_start_at[0] is None
    # Batas restart tercapai -> crash permanen, bukan error spawn.
    assert rt.states[0] == STATE_CRASHED


def test_crash_tanpa_auto_restart_masuk_state_crashed(tmp_path):
    rt = make_runtime(tmp_path)
    rt._allow_auto_restart = False
    rt.procs[0] = FakeProc(pid=61, returncode=1)
    rt._exit_handled[0] = False
    events = rt.poll()
    assert rt.states[0] == STATE_CRASHED
    assert rt._pending_start_at[0] is None
    assert not any("auto-restart" in msg for _lvl, msg in events)


def test_log_queue_dibatasi_dan_buang_baris_terlama(tmp_path):
    rt = make_runtime(tmp_path)
    small = queue.Queue(maxsize=2)
    rt.queues[0] = small
    for line in ("satu\n", "dua\n", "tiga\n", "empat\n"):
        rt._put_queue_line(0, line)
    drained = rt.drain_lines()
    assert drained[0] == ["tiga\n", "empat\n"]
    assert small.qsize() == 0


def test_status_overall_recovery_crashed_dan_bridge_unavailable(tmp_path):
    rt = make_runtime(
        tmp_path,
        health_checker=lambda url, token, timeout: (False, "bridge tidak berjalan", {}),
    )

    # Bridge recovery (auto-restart terjadwal) + bot sehat -> starting.
    rt.states = [STATE_RECOVERY, STATE_HEALTHY]
    rt.procs = [None, FakeProc(pid=3)]
    rt._exit_handled = [True, False]
    assert rt.status().overall == STATE_STARTING

    # Bot online tetapi bridge crash -> bridge_unavailable (bukan sekadar error).
    rt.states = [STATE_CRASHED, STATE_HEALTHY]
    assert rt.status().overall == STATE_BRIDGE_UNAVAILABLE

    # Bridge crash + bot berhenti -> error.
    rt.states = [STATE_CRASHED, STATE_STOPPED]
    rt.procs = [None, None]
    assert rt.status().overall == STATE_ERROR


def test_poll_menjalankan_restart_tertunda(tmp_path, monkeypatch):
    rt = make_runtime(tmp_path)
    rt._allow_auto_restart = True
    calls = []

    def fake_start(idx):
        calls.append(idx)
        from tools.runtime_models import CommandResult

        return CommandResult.success("ok")

    monkeypatch.setattr(rt, "start_component", fake_start)
    rt._pending_start_at[0] = time.monotonic() - 1
    events = rt.poll()
    assert calls == [0]
    assert rt._pending_start_at[0] is None
    assert any("auto-restart" in msg for _lvl, msg in events)


def test_start_awal_gagal_tidak_menjadwalkan_auto_restart(tmp_path, monkeypatch):
    rt = make_runtime(tmp_path)
    monkeypatch.setattr(
        "tools.runtime_native.subprocess.Popen",
        lambda *a, **k: (_ for _ in ()).throw(OSError("spawn gagal")),
    )
    res = rt.start()
    assert not res.ok
    assert rt.states[0] == STATE_ERROR
    assert rt._pending_start_at == [None, None]
    assert rt._allow_auto_restart is False
    assert rt.restart_counts == [0, 0]
    assert not any("auto-restart" in msg for _lvl, msg in rt.drain_events())


def test_generasi_lama_tidak_menjalankan_bot_setelah_runtime_direstart(tmp_path, monkeypatch):
    rt = make_runtime(tmp_path)
    calls = []

    def fake_start(idx):
        calls.append(idx)
        from tools.runtime_models import CommandResult

        return CommandResult.success("ok")

    monkeypatch.setattr(rt, "start_component", fake_start)
    rt._allow_auto_restart = True
    rt._health_checker = lambda url, token, timeout: (True, "OK", {})
    rt._generation = 7
    rt._wait_health_then_bot(generation=6)
    assert calls == []
    rt._wait_health_then_bot(generation=7)
    assert calls == [1]


def test_stop_menghentikan_proses_dan_membersihkan_pid(tmp_path, monkeypatch):
    rt = make_runtime(tmp_path)

    def fake_kill(proc):
        proc.killed = True
        proc.returncode = -9

    monkeypatch.setattr(rt, "_kill_process", fake_kill)
    proc = FakeProc(pid=88)
    rt.procs[0] = proc
    rt._allow_auto_restart = True
    rt._pending_start_at[0] = time.monotonic() + 999
    rt._write_pid_file({"bridge": 88})
    res = rt.stop()
    assert res.ok
    assert proc.killed
    assert rt.procs == [None, None]
    assert rt.states == [STATE_STOPPED, STATE_STOPPED]
    assert rt._pending_start_at == [None, None]
    assert not rt.pid_file.exists()


def test_restart_komponen_menjadwalkan_start_ulang(tmp_path, monkeypatch):
    rt = make_runtime(tmp_path)
    monkeypatch.setattr(rt, "_kill_process", lambda proc: setattr(proc, "returncode", -9))
    rt.procs[0] = FakeProc(pid=42)
    rt.restart_counts[0] = 2
    res = rt.restart_component(0)
    assert res.ok
    assert rt.procs[0] is None
    assert rt.restart_counts[0] == 0
    assert rt._pending_start_at[0] is not None
    assert rt._pending_start_at[0] > time.monotonic()


def test_stale_pid_dibersihkan_dan_deteksi_orphan(tmp_path, monkeypatch):
    rt = make_runtime(tmp_path)
    rt._write_pid_file({"bridge": 999999, "bot": 12345})
    alive = {12345: True}
    monkeypatch.setattr("tools.runtime_native.is_pid_alive", lambda pid: alive.get(pid, False))
    monkeypatch.setattr(rt, "_is_expected_native_process", lambda pid, comp: pid == 12345)
    warnings = rt.cleanup_stale_pid_entries()
    assert any("999999" in w for w in warnings)
    entries = rt._read_pid_file()
    assert entries == {"bot": 12345}

    rt._port_checker = lambda: False
    running, detect_warnings = rt.detect_state()
    assert running
    assert any("di luar GUI" in w for w in detect_warnings)


def test_wait_health_menjalankan_bot_dan_menghormati_stop(tmp_path, monkeypatch):
    rt = make_runtime(tmp_path)
    started = []

    def fake_start(idx):
        started.append(idx)
        from tools.runtime_models import CommandResult

        return CommandResult.success("ok")

    monkeypatch.setattr(rt, "start_component", fake_start)
    rt._allow_auto_restart = True
    rt._health_checker = lambda url, token, timeout: (True, "OK", {})
    rt._wait_health_then_bot()
    assert started == [1]
    assert any("bridge sehat" in msg for _lvl, msg in rt.drain_events())

    started.clear()
    rt._stop_event.set()
    rt._wait_health_then_bot()
    assert started == []


def test_status_overall_healthy_dan_health_cache(tmp_path):
    calls = []

    def fake_health(url, token, timeout):
        calls.append((url, token))
        return True, "OK (browser=True, verified=True)", {}

    rt = make_runtime(tmp_path, health_checker=fake_health)
    rt.procs[0] = FakeProc(pid=1)
    rt.procs[1] = FakeProc(pid=2)
    rt.states = [STATE_HEALTHY, STATE_HEALTHY]
    rt._exit_handled = [False, False]
    status = rt.status()
    assert status.overall == STATE_HEALTHY
    assert status.health_ok
    assert all(c.state == STATE_HEALTHY for c in status.components)
    count = len(calls)
    rt.status()
    assert len(calls) == count  # cache TTL


def test_pid_file_v2_signature_dan_kompatibel_legacy(tmp_path):
    import json

    rt = make_runtime(tmp_path)
    rt._write_pid_file({"bridge": 111})
    payload = json.loads(rt.pid_file.read_text(encoding="utf-8"))
    assert payload["version"] == 2
    assert payload["entries"]["bridge"]["pid"] == 111
    assert (
        payload["entries"]["bridge"]["signature"]
        == "perchance_chat_api.main:app"
    )
    assert rt._read_pid_file() == {"bridge": 111}

    rt.pid_file.write_text(json.dumps({"bridge": 222, "bot": "333"}), encoding="utf-8")
    assert rt._read_pid_file() == {"bridge": 222, "bot": 333}
    assert rt._read_pid_records()["bridge"]["signature"] == ""


def test_ownership_check_lebih_ketat_dan_signature_record(tmp_path, monkeypatch):
    rt = make_runtime(tmp_path)
    cmdlines = {
        10: "C:\\Python\\python.exe -u main.py",
        11: "C:\\Python\\python.exe other_main.py",
        12: "C:\\Python\\python.exe -u main.py --monitor",
        13: "C:\\Python\\python.exe -m uvicorn perchance_chat_api.main:app --port 8000",
        14: "C:\\Python\\python.exe -m uvicorn perchance_chat_api.main:app --port 9000",
    }
    monkeypatch.setattr(
        "tools.runtime_native._process_commandline",
        lambda pid: cmdlines.get(pid, ""),
    )
    assert rt._is_expected_native_process(10, "bot") is True
    assert rt._is_expected_native_process(11, "bot") is False
    assert rt._is_expected_native_process(12, "bot") is False
    assert rt._is_expected_native_process(13, "bridge") is True
    assert rt._is_expected_native_process(14, "bridge") is False
    assert rt._is_expected_pid_record(
        "bot", {"pid": 10, "signature": "-u main.py"}
    )
    assert not rt._is_expected_pid_record(
        "bot", {"pid": 10, "signature": "salah"}
    )


def test_orphan_dikenali_di_status_dan_stop_tidak_bunuh_unknown(tmp_path, monkeypatch):
    rt = make_runtime(tmp_path, port_checker=lambda: True)
    rt._write_pid_file({"bridge": 5150, "bot": 4242})
    monkeypatch.setattr("tools.runtime_native.is_pid_alive", lambda pid: pid in {5150, 4242})
    monkeypatch.setattr(
        rt, "_is_expected_native_process", lambda pid, comp: (pid, comp) == (5150, "bridge")
    )
    killed: list[int] = []
    monkeypatch.setattr(rt, "_kill_pid_tree", lambda pid: killed.append(pid))

    running, warnings = rt.detect_state()
    assert running is True
    assert any("5150" in w and "orphan dikenali" in w for w in warnings)
    assert any("4242" in w and "bukan proses native" in w for w in warnings)

    status = rt.status()
    bridge = status.component("bridge")
    bot = status.component("bot")
    assert bridge is not None and bridge.state == "degraded"
    assert "5150" in bridge.detail and "orphan dikenali" in bridge.detail
    assert bot is not None and bot.state == "stopped"

    result = rt.stop()
    assert result.ok
    assert killed == [5150]
    assert any("4242" in msg and "tidak dihentikan" in msg for _lvl, msg in rt.drain_events())
    assert not rt.pid_file.exists()


def test_cleanup_mempertahankan_pid_hidup_tak_dikenal_tanpa_membunuh(tmp_path, monkeypatch):
    rt = make_runtime(tmp_path)
    rt._write_pid_file({"bot": 333})
    monkeypatch.setattr("tools.runtime_native.is_pid_alive", lambda pid: pid == 333)
    monkeypatch.setattr(rt, "_is_expected_native_process", lambda pid, comp: False)
    killed: list[int] = []
    monkeypatch.setattr(rt, "_kill_pid_tree", lambda pid: killed.append(pid))

    warnings = rt.cleanup_stale_pid_entries()
    assert warnings == []
    assert killed == []
    assert rt._read_pid_file() == {"bot": 333}
    assert rt.pid_file.exists()

    result = rt.stop()
    assert result.ok
    assert killed == []
    assert any("333" in msg and "tidak dihentikan" in msg for _lvl, msg in rt.drain_events())
    assert not rt.pid_file.exists()
