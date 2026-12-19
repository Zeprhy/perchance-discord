from __future__ import annotations

import urllib.error

from tools.runtime_base import check_health


class _FakeResponse:
    def __init__(self, status: int, body: str) -> None:
        self.status = status
        self._body = body

    def read(self) -> bytes:
        return self._body.encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _patch_urlopen(monkeypatch, response):
    monkeypatch.setattr(
        "tools.runtime_base.urllib.request.urlopen", lambda request, timeout: response
    )


def test_check_health_ready_true_dan_detail_backend(monkeypatch):
    _patch_urlopen(
        monkeypatch,
        _FakeResponse(
            200,
            '{"status":"ok","ready":true,"verified":true,'
            '"browser_started":false,"backend":{}}',
        ),
    )
    ok, detail, data = check_health("http://x/v1/health")
    assert ok is True
    assert "browser=False" in detail
    assert "verified=True" in detail
    assert data["ready"] is True


def test_check_health_ready_false_tidak_ok(monkeypatch):
    _patch_urlopen(
        monkeypatch,
        _FakeResponse(200, '{"status":"ok","ready":false}'),
    )
    ok, detail, _data = check_health("http://x/v1/health")
    assert ok is False
    assert detail.startswith("belum siap")
    assert "status=ok" in detail


def test_check_health_legacy_status_ok_masih_ok(monkeypatch):
    _patch_urlopen(monkeypatch, _FakeResponse(200, '{"status":"ok"}'))
    ok, _detail, _data = check_health("http://x/v1/health")
    assert ok is True


def test_check_health_status_error_ditolak(monkeypatch):
    _patch_urlopen(monkeypatch, _FakeResponse(200, '{"status":"error"}'))
    ok, detail, _data = check_health("http://x/v1/health")
    assert ok is False
    assert "belum siap" in detail


def test_check_health_status_degraded_dan_recovering_ditandai(monkeypatch):
    _patch_urlopen(
        monkeypatch, _FakeResponse(200, '{"status":"degraded","ready":true}')
    )
    ok, detail, _data = check_health("http://x/v1/health")
    assert ok is True
    assert "[status=degraded]" in detail


def test_check_health_status_pada_backend_dipakai_sebagai_fallback(monkeypatch):
    _patch_urlopen(
        monkeypatch,
        _FakeResponse(
            200, '{"status":"ok","backend":{"browser_started":true,"verified":false}}'
        ),
    )
    ok, detail, _data = check_health("http://x/v1/health")
    assert ok is True
    assert "browser=True" in detail
    assert "verified=False" in detail


def test_check_health_http_error_dan_gagal_koneksi(monkeypatch):
    def raise_http_error(request, timeout):
        raise urllib.error.HTTPError("url", 503, "Service Unavailable", None, None)

    monkeypatch.setattr(
        "tools.runtime_base.urllib.request.urlopen", raise_http_error
    )
    ok, detail, data = check_health("http://x/v1/health")
    assert ok is False
    assert detail == "HTTP 503"
    assert data == {}

    def raise_conn_error(request, timeout):
        raise OSError("connection refused")

    monkeypatch.setattr(
        "tools.runtime_base.urllib.request.urlopen", raise_conn_error
    )
    ok, detail, _data = check_health("http://x/v1/health")
    assert ok is False
    assert detail.startswith("FAIL")


def test_check_health_token_dikirim(monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout):
        seen["auth"] = request.get_header("Authorization")
        return _FakeResponse(200, '{"status":"ok"}')

    monkeypatch.setattr("tools.runtime_base.urllib.request.urlopen", fake_urlopen)
    ok, _detail, _data = check_health("http://x/v1/health", token="rahasia")
    assert ok is True
    assert seen["auth"] == "Bearer rahasia"


def test_check_health_http_200_dengan_ready_true_typical_bridge_payload(monkeypatch):
    _patch_urlopen(
        monkeypatch,
        _FakeResponse(
            200,
            '{"status":"ok","ready":true,"verified":false,"browser_started":true,'
            '"version":"1.0.0","backend":{"backend":"perchance-browser",'
            '"mode":"launched","browser_started":true,"verified":false}}',
        ),
    )
    ok, detail, data = check_health("http://x/v1/health")
    assert ok is True
    assert data["backend"]["mode"] == "launched"
    assert "OK" in detail
