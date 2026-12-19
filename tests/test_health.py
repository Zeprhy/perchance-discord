from core.health import classify_bridge_health


def test_payload_bukan_dict_berarti_unavailable():
    info = classify_bridge_health(None)
    assert info["reachable"] is False
    assert info["ready"] is False
    assert info["state"] == "unavailable"
    assert "tidak dapat dihubungi" in info["detail"]


def test_payload_legacy_status_ok_dianggap_ready():
    info = classify_bridge_health({"status": "ok"})
    assert info["reachable"] is True
    assert info["ready"] is True
    assert info["state"] == "ready"
    assert info["degraded"] is False


def test_ready_false_menang_dari_status_ok():
    info = classify_bridge_health({"status": "ok", "ready": False})
    assert info["ready"] is False
    assert info["state"] == "not_ready"


def test_status_error_tidak_ready():
    info = classify_bridge_health({"status": "error"})
    assert info["ready"] is False
    assert info["state"] == "not_ready"


def test_status_degraded_ready_tapi_terdegradasi():
    info = classify_bridge_health({"status": "degraded"})
    assert info["ready"] is True
    assert info["state"] == "degraded"
    assert info["degraded"] is True
    assert "status=degraded" in info["detail"]


def test_payload_baru_verified_dan_browser_started():
    info = classify_bridge_health(
        {
            "status": "ok",
            "ready": True,
            "verified": True,
            "browser_started": False,
            "backend": {"browser_started": True, "verified": False},
        }
    )
    # Field top-level menang atas backend.
    assert info["verified"] is True
    assert info["browser_started"] is False
    assert info["ready"] is True
    assert info["state"] == "ready"
    assert "verified=True" in info["detail"]


def test_verified_tidak_memblokir_ready():
    info = classify_bridge_health(
        {"status": "ok", "ready": True, "verified": False, "browser_started": True}
    )
    assert info["ready"] is True
    assert info["verified"] is False
