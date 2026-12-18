from datetime import datetime

from tools import monitor


def test_monitor_log_path_is_dated():
    path = monitor.monitor_log_path(datetime(2026, 12, 18, 9, 30))
    assert path == monitor.LOGS_DIR / "monitor-20261218.log"


def test_monitor_health_request_uses_bearer_token(monkeypatch):
    monkeypatch.setattr(monitor, "PERCHANCE_BEARER_TOKEN", "rahasia")
    request = monitor.build_health_request()
    assert request.full_url == monitor.HEALTH_URL
    assert request.get_header("Authorization") == "Bearer rahasia"


def test_monitor_health_request_without_token(monkeypatch):
    monkeypatch.setattr(monitor, "PERCHANCE_BEARER_TOKEN", "")
    request = monitor.build_health_request()
    assert request.get_header("Authorization") is None
