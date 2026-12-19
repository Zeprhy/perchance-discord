import json
import logging

import httpx

from core.bridge_client import PerchanceBridgeClient
from core.correlation import (
    correlation_scope,
    get_correlation_id,
    new_correlation_id,
)
from core.logging_setup import JsonLogFormatter


def test_json_log_formatter_menyertakan_correlation_dan_field():
    with correlation_scope("abc123"):
        record = logging.LogRecord(
            "core.bot", logging.INFO, __file__, 1, "balasan terkirim", (), None
        )
        record.event = "reply_sent"
        record.char_id = "seika"
        record.duration_ms = 42
        data = json.loads(JsonLogFormatter().format(record))

    assert data["correlation_id"] == "abc123"
    assert data["event"] == "reply_sent"
    assert data["char_id"] == "seika"
    assert data["duration_ms"] == 42
    assert data["level"] == "INFO"
    assert data["message"] == "balasan terkirim"


def test_correlation_id_dibersihkan_setelah_scope():
    before = get_correlation_id()
    with correlation_scope("cid-scope"):
        assert get_correlation_id() == "cid-scope"
        assert len(new_correlation_id()) == 12
    assert get_correlation_id() == before


async def test_correlation_id_dikirim_ke_bridge_lewat_header():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("X-Correlation-ID"))
        return httpx.Response(200, json={"status": "ok"})

    client = PerchanceBridgeClient(
        "http://bridge.test", transport=httpx.MockTransport(handler)
    )
    try:
        with correlation_scope("cid-kirim"):
            await client.health()
        assert seen == ["cid-kirim"]
        # Tanpa correlation id, header tidak dipaksakan.
        await client.health()
        assert seen == ["cid-kirim", None]
    finally:
        await client.tutup()
