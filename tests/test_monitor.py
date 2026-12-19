from datetime import datetime

from tools import monitor
from tools.runtime_models import (
    STATE_BRIDGE_UNAVAILABLE,
    STATE_CRASHED,
    STATE_DEGRADED,
    STATE_ERROR,
    STATE_HEALTHY,
    STATE_RECOVERY,
    STATE_STARTING,
    STATE_STOPPED,
    STATE_UNKNOWN,
)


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


def test_monitor_state_labels_lengkap_untuk_semua_state_runtime():
    # _apply_runtime_status memakai STATE_LABELS/STATE_COLORS; state baru dari
    # Phase 5 harus punya label + warna agar GUI tidak menampilkan mentahan.
    for state in (
        STATE_HEALTHY,
        STATE_STARTING,
        STATE_DEGRADED,
        STATE_ERROR,
        STATE_STOPPED,
        STATE_UNKNOWN,
        STATE_CRASHED,
        STATE_RECOVERY,
        STATE_BRIDGE_UNAVAILABLE,
    ):
        assert state in monitor.STATE_LABELS, f"label hilang untuk {state}"
        assert state in monitor.STATE_COLORS, f"warna hilang untuk {state}"
        assert monitor.STATE_LABELS[state]
    assert monitor.STATE_LABELS[STATE_CRASHED] == "crash"
    assert monitor.STATE_LABELS[STATE_RECOVERY] == "pulih otomatis"
    assert monitor.STATE_LABELS[STATE_BRIDGE_UNAVAILABLE] == "bridge putus"
