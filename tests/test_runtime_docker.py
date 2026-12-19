from __future__ import annotations

import subprocess
from pathlib import Path

from tools.runtime_docker import DockerRuntime, parse_compose_ps
from tools.runtime_models import (
    STATE_HEALTHY,
    STATE_STARTING,
    STATE_STOPPED,
)


def cp(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr=stderr)


def make_docker(tmp_path: Path, **kwargs) -> DockerRuntime:
    compose = tmp_path / "docker-compose.yml"
    compose.write_text("services: {}\n", encoding="utf-8")
    defaults = dict(
        project_dir=tmp_path,
        compose_file=compose,
        health_url="http://127.0.0.1:8000/v1/health",
        health_token="rahasia",
        startup_wait_seconds=0.05,
        docker_exe="docker",
        compose_command=["docker", "compose"],
        port_checker=lambda: False,
        health_checker=lambda url, token, timeout: (True, "OK", {}),
    )
    defaults.update(kwargs)
    return DockerRuntime(**defaults)


def fake_docker(monkeypatch, handler, *, compose_available=True):
    calls = []

    def which(name):
        if name == "docker" and compose_available:
            return "C:/fake/docker.exe"
        return None

    monkeypatch.setattr("tools.runtime_docker.shutil.which", which)

    def run(args, **kwargs):
        calls.append(list(args))
        return handler(list(args))

    monkeypatch.setattr("tools.runtime_docker.run_capture", run)
    return calls


def test_parse_compose_ps_json_lines_dan_array():
    lines = (
        '{"Service":"bridge","State":"running","Health":"healthy","Name":"proj-bridge-1"}\n'
        '{"Service":"bot","State":"running","ExitCode":0,"Name":"proj-bot-1"}\n'
    )
    parsed = parse_compose_ps(lines)
    assert parsed["bridge"]["health"] == "healthy"
    assert parsed["bot"]["state"] == "running"

    array = '[{"service":"bridge","state":"exited","exitcode":0}]'
    parsed2 = parse_compose_ps(array)
    assert parsed2["bridge"]["state"] == "exited"
    assert parse_compose_ps("") == {}
    assert parse_compose_ps("bukan json") == {}


def test_preflight_docker_tidak_tersedia(tmp_path, monkeypatch):
    rt = DockerRuntime(
        project_dir=tmp_path,
        compose_file=tmp_path / "docker-compose.yml",
        health_url="http://127.0.0.1:8000/v1/health",
        compose_command=None,
        docker_exe=None,
    )
    monkeypatch.setattr("tools.runtime_docker.shutil.which", lambda name: None)
    res = rt.preflight()
    assert not res.ok
    compose_check = next(c for c in res.checks if c.name == "Docker Compose")
    assert not compose_check.ok
    assert "tidak tersedia" in compose_check.detail or "tidak ditemukan" in compose_check.detail


def test_preflight_daemon_mati_dan_config_invalid(tmp_path, monkeypatch):
    rt = make_docker(tmp_path)
    fake_docker(monkeypatch, lambda args: cp(1, stderr="Cannot connect to the Docker daemon"))
    res = rt.preflight()
    assert not res.ok
    daemon = next(c for c in res.checks if c.name == "Docker daemon")
    assert not daemon.ok
    assert "Cannot connect" in daemon.detail

    def handler_config_invalid(args):
        if args[-1] == "info":
            return cp(0, stdout="Server Version: 24")
        if "config" in args:
            return cp(1, stderr="yaml: line 3: invalid")
        return cp(0)

    rt2 = make_docker(tmp_path)
    fake_docker(monkeypatch, handler_config_invalid)
    res2 = rt2.preflight()
    assert not res2.ok
    config = next(c for c in res2.checks if c.name == "Compose config")
    assert not config.ok
    assert "valid" in config.detail


def test_preflight_port_conflict_dan_port_managed_other(tmp_path, monkeypatch):
    rt = make_docker(tmp_path, port_checker=lambda: True)
    monkeypatch.setattr("tools.runtime_docker.find_listening_pid", lambda port: 5555)

    def handler(args):
        if args[-1] == "info":
            return cp(0, stdout="ok")
        if "config" in args:
            return cp(0)
        if "ps" in args:
            return cp(0, stdout="")
        return cp(0)

    fake_docker(monkeypatch, handler)
    res = rt.preflight()
    port_check = next(c for c in res.checks if c.name == "Port 8000")
    assert not port_check.ok
    assert "5555" in port_check.detail
    assert not res.ok

    res_other = rt.preflight(port_managed_by_other=True)
    port_other = next(c for c in res_other.checks if c.name == "Port 8000")
    assert port_other.ok
    assert "dihentikan" in port_other.detail
    assert res_other.ok


def test_preflight_port_dipakai_container_sendiri(tmp_path, monkeypatch):
    rt = make_docker(tmp_path, port_checker=lambda: True)

    def handler(args):
        if args[-1] == "info":
            return cp(0)
        if "config" in args:
            return cp(0)
        if "ps" in args:
            return cp(0, stdout="container-id-123\n")
        return cp(0)

    fake_docker(monkeypatch, handler)
    res = rt.preflight()
    assert res.ok
    port_check = next(c for c in res.checks if c.name == "Port 8000")
    assert port_check.ok
    assert "container" in port_check.detail


def test_start_sukses_dan_gagal(tmp_path, monkeypatch):
    rt = make_docker(tmp_path)
    calls = fake_docker(monkeypatch, lambda args: cp(0, stdout="started"))
    res = rt.start()
    assert res.ok
    assert any("up" in c and "-d" in c and "--build" in c for c in calls)
    assert all("-v" not in c and "down" not in c for c in calls)

    def handler_fail(args):
        return cp(1, stderr="build gagal")

    rt2 = make_docker(tmp_path)
    fake_docker(monkeypatch, handler_fail)
    res2 = rt2.start()
    assert not res2.ok
    assert "build gagal" in res2.message


def test_stop_dan_larangan_down_volume(tmp_path, monkeypatch):
    rt = make_docker(tmp_path)
    calls = fake_docker(monkeypatch, lambda args: cp(0))
    reason = rt._compose(["down", "-v"])
    proc, error = reason
    assert proc is None and "down" in error
    proc2, error2 = rt._compose(["stop", "-v"])
    assert proc2 is None and "volume" in error2
    assert calls == []  # tidak pernah memanggil docker untuk perintah berbahaya

    res = rt.stop()
    assert res.ok
    assert calls and calls[-1][-1] == "stop"
    assert all("-v" not in c for c in calls)

    rt2 = make_docker(tmp_path)
    fake_docker(monkeypatch, lambda args: cp(1, stderr="stop gagal"))
    res2 = rt2.stop()
    assert not res2.ok
    assert "stop gagal" in res2.message


def test_logs_restart_dan_komponen_tidak_dikenal(tmp_path, monkeypatch):
    rt = make_docker(tmp_path)

    def handler(args):
        if "logs" in args:
            return cp(0, stdout="log bridge\n")
        if "restart" in args:
            return cp(0, stdout="restarted")
        return cp(0)

    calls = fake_docker(monkeypatch, handler)
    assert rt.logs("bridge", tail=50) == "log bridge\n"
    assert any("logs" in c and "--tail" in c and "50" in c and "bridge" in c for c in calls)
    res = rt.restart("bot")
    assert res.ok
    assert any("restart" in c and "bot" in c for c in calls)
    assert "tidak dikenal" in rt.logs("unknown")
    assert not rt.restart("unknown").ok


def test_status_memeta_state_dan_health(tmp_path, monkeypatch):
    rt = make_docker(
        tmp_path,
        health_checker=lambda url, token, timeout: (True, "OK (browser=True, verified=True)", {}),
    )
    ps_output = (
        '{"Service":"bridge","State":"running","Health":"healthy","Name":"p-bridge"}\n'
        '{"Service":"bot","State":"running","Name":"p-bot"}\n'
    )
    fake_docker(monkeypatch, lambda args: cp(0, stdout=ps_output))
    status = rt.status()
    assert status.overall == STATE_HEALTHY
    assert status.health_ok
    assert [c.state for c in status.components] == [STATE_HEALTHY, STATE_HEALTHY]

    ps_stopped = (
        '{"Service":"bridge","State":"exited","ExitCode":143}\n'
        '{"Service":"bot","State":"exited","ExitCode":0}\n'
    )
    rt2 = make_docker(tmp_path)
    fake_docker(monkeypatch, lambda args: cp(0, stdout=ps_stopped))
    status2 = rt2.status()
    assert status2.overall == STATE_STOPPED
    assert [c.state for c in status2.components] == [STATE_STOPPED, STATE_STOPPED]

    ps_starting = '{"Service":"bridge","State":"restarting"}\n'
    rt3 = make_docker(tmp_path)
    fake_docker(monkeypatch, lambda args: cp(0, stdout=ps_starting))
    status3 = rt3.status()
    assert status3.component("bridge").state == STATE_STARTING


def test_status_saat_compose_gagal_dan_detect_state(tmp_path, monkeypatch):
    rt = make_docker(tmp_path)
    fake_docker(monkeypatch, lambda args: cp(1, stderr="daemon mati"))
    status = rt.status()
    assert status.components
    assert all(c.state == "error" for c in status.components)

    rt2 = make_docker(tmp_path)
    ps_running = '{"Service":"bridge","State":"running","Health":"healthy"}\n'
    calls = fake_docker(
        monkeypatch,
        lambda args: cp(1, stderr="daemon mati") if args[-1] == "info" else cp(0, stdout=ps_running),
    )
    available, running, detail = rt2.detect_state()
    assert available is False and running is False
    assert "daemon" in detail or "mati" in detail

    rt3 = make_docker(tmp_path)
    fake_docker(monkeypatch, lambda args: cp(0, stdout="ok") if args[-1] == "info" else cp(0, stdout=ps_running))
    available, running, detail = rt3.detect_state()
    assert available is True and running is True
