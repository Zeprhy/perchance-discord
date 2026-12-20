import base64
import json

import httpx
import pytest

from core.bridge_client import PerchanceBridgeClient
from core.config import CHAT_SETTINGS, MAX_MEMORY_CHARS


def _make_client(handler, api_key: str = "") -> PerchanceBridgeClient:
    return PerchanceBridgeClient(
        "http://bridge.test",
        api_key=api_key,
        timeout=5.0,
        transport=httpx.MockTransport(handler),
    )


def _json_body(request: httpx.Request) -> dict:
    return json.loads(request.content.decode("utf-8"))


async def test_simpan_memori_memakai_patch_json_body():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, _json_body(request)))
        return httpx.Response(200, json={"id": "chat_1"})

    client = _make_client(handler)
    try:
        await client.simpan_memori("chat_1", "ringkasan memori")
        await client.simpan_memori("chat_1", "   ")

        panjang = "x" * (MAX_MEMORY_CHARS + 100)
        await client.simpan_memori("chat_1", panjang)
    finally:
        await client.tutup()

    assert len(seen) == 2
    assert seen[0] == (
        "PATCH",
        "/v1/chats/chat_1",
        {"memory": "ringkasan memori"},
    )
    assert seen[1][0:2] == ("PATCH", "/v1/chats/chat_1")
    assert len(seen[1][2]["memory"]) == MAX_MEMORY_CHARS


async def test_simpan_pengaturan_chat_patch():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, _json_body(request)))
        return httpx.Response(200, json={"id": "chat_1"})

    client = _make_client(handler)
    try:
        await client.simpan_pengaturan_chat("chat_1", CHAT_SETTINGS)
    finally:
        await client.tutup()

    assert seen == [("PATCH", "/v1/chats/chat_1", {"settings": CHAT_SETTINGS})]


async def test_ambil_pesan_terakhir_mengirim_limit():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["limit"] == "6"
        return httpx.Response(
            200,
            json=[{"content": "satu"}, {"content": "dua"}],
        )

    client = _make_client(handler)
    try:
        messages = await client.ambil_pesan_terakhir("chat_1", limit=6)
    finally:
        await client.tutup()

    assert [m["content"] for m in messages] == ["satu", "dua"]


async def test_generate_image_chat_tidak_menjadi_pesan():
    raw = b"fake-png-bytes"
    data_url = "data:image/png;base64," + base64.b64encode(raw).decode()
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _json_body(request)
        seen.append((request.method, request.url.path, body))
        return httpx.Response(201, json={"id": "img_1", "data_url": data_url})

    client = _make_client(handler)
    try:
        img_bytes, img_url = await client.generate_image("chat_1", "kucing")
    finally:
        await client.tutup()

    assert img_bytes == raw
    assert img_url is None
    assert seen[0][0:2] == ("POST", "/v1/chats/chat_1/images")
    assert seen[0][2]["as_message"] is False
    assert seen[0][2]["prompt"] == "kucing"


async def test_generate_image_fallback_saat_chat_404():
    raw = b"fallback-bytes"
    data_url = "data:image/png;base64," + base64.b64encode(raw).decode()
    seen_paths = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        if request.url.path == "/v1/chats/chat_1/images":
            return httpx.Response(404, json={"detail": "chat not found"})
        return httpx.Response(201, json={"id": "img_2", "data_url": data_url})

    client = _make_client(handler)
    try:
        img_bytes, _ = await client.generate_image("chat_1", "kucing")
    finally:
        await client.tutup()

    assert img_bytes == raw
    assert seen_paths == ["/v1/chats/chat_1/images", "/v1/images"]


async def test_health_mengirim_bearer_token():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer rahasia"
        return httpx.Response(200, json={"status": "ok", "backend": {}})

    client = _make_client(handler, api_key="rahasia")
    try:
        result = await client.health()
    finally:
        await client.tutup()

    assert result == {"status": "ok", "backend": {}}


async def test_generate_balasan_mengambil_pesan_terakhir():
    def handler(request: httpx.Request) -> httpx.Response:
        body = _json_body(request)
        assert request.url.path == "/v1/chats/chat_1/generate"
        assert body == {"num_messages": 1, "speaker": "Seika"}
        return httpx.Response(
            200,
            json={
                "messages": [
                    {"content": "lama"},
                    {"content": "  balasan baru  "},
                ]
            },
        )

    client = _make_client(handler)
    try:
        reply = await client.generate_balasan("chat_1", "Seika")
    finally:
        await client.tutup()

    assert reply == "balasan baru"

async def test_generate_balasan_stream_mengirim_token_dan_mengembalikan_hasil_done():
    tokens = []
    body_seen = []

    async def on_token(text):
        tokens.append(text)

    def handler(request: httpx.Request) -> httpx.Response:
        body_seen.append(_json_body(request))
        events = [
            {"type": "token", "text": "Ha"},
            {"type": "token", "text": "lo!"},
            {
                "type": "done",
                "raw_text": "[[Seika]]: Halo!",
                "messages": [{"content": "Halo!"}],
            },
        ]
        raw = "".join(f"data: {json.dumps(e)}\n\n" for e in events)
        return httpx.Response(
            200,
            text=raw,
            headers={"content-type": "text/event-stream"},
        )

    client = _make_client(handler)
    try:
        result = await client.generate_balasan_stream(
            "chat_1",
            "Seika",
            extra_instruction="Konteks grup",
            on_token=on_token,
        )
    finally:
        await client.tutup()

    assert result == "Halo!"
    assert tokens == ["Ha", "lo!"]
    assert body_seen == [
        {
            "num_messages": 1,
            "speaker": "Seika",
            "extra_instruction": "Konteks grup",
        }
    ]


async def test_generate_balasan_stream_mengangkat_error_event():
    from core.bridge_client import BridgeGenerationError

    def handler(request: httpx.Request) -> httpx.Response:
        raw = (
            'data: {"type":"error","detail":"sibuk","code":"too_many_requests"}\n\n'
        )
        return httpx.Response(200, text=raw)

    client = _make_client(handler)
    try:
        try:
            await client.generate_balasan_stream("chat_1", "Seika")
        except BridgeGenerationError as exc:
            assert "sibuk" in str(exc)
            assert exc.status_code == 429
        else:
            raise AssertionError("BridgeGenerationError tidak diangkat")
    finally:
        await client.tutup()


async def test_ambil_chat_dan_daftar_pesan():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/chats/chat_1":
            return httpx.Response(200, json={"id": "chat_1", "title": "Discord-Seika"})
        return httpx.Response(
            200,
            json=[{"id": "m1", "role": "assistant", "content": "hai"}],
        )

    client = _make_client(handler)
    try:
        chat = await client.ambil_chat("chat_1")
        messages = await client.daftar_pesan("chat_1", limit=10)
    finally:
        await client.tutup()

    assert chat == {"id": "chat_1", "title": "Discord-Seika"}
    assert messages == [{"id": "m1", "role": "assistant", "content": "hai"}]


# ---------------------------------------------------------------------------
# Phase 4: retry aman vs rekonsiliasi balasan tersimpan (anti pesan dobel)
# ---------------------------------------------------------------------------


def test_is_safe_nonstream_retry_matriks():
    from core.bridge_client import _is_safe_nonstream_retry

    def _http_error(status: int, json_body=None, text: str = "") -> httpx.HTTPStatusError:
        request = httpx.Request("POST", "http://bridge.test/x")
        if json_body is not None:
            response = httpx.Response(status, request=request, json=json_body)
        else:
            response = httpx.Response(status, request=request, text=text)
        return httpx.HTTPStatusError("err", request=request, response=response)

    # Connect gagal sebelum request terkirim -> aman.
    assert _is_safe_nonstream_retry(httpx.ConnectError("down")) is True
    assert _is_safe_nonstream_retry(httpx.ConnectTimeout("down")) is True
    # Error bridge bercoded (terjadi sebelum persistensi) -> aman.
    assert (
        _is_safe_nonstream_retry(
            _http_error(502, json_body={"detail": "x", "code": "fetch_failure"})
        )
        is True
    )
    assert (
        _is_safe_nonstream_retry(
            _http_error(429, json_body={"detail": "sibuk", "code": "too_many_requests"})
        )
        is True
    )
    # 502/503 dari proxy tanpa code -> ambigu, tidak aman.
    assert _is_safe_nonstream_retry(_http_error(502, text="Bad Gateway")) is False
    assert _is_safe_nonstream_retry(_http_error(503, text="Service Unavailable")) is False
    # Body bukan JSON -> tidak aman.
    assert _is_safe_nonstream_retry(_http_error(502, text="{broken")) is False
    # Timeout/putus di tengah request -> ambigu, tidak aman.
    assert _is_safe_nonstream_retry(httpx.ReadTimeout("slow")) is False
    assert _is_safe_nonstream_retry(httpx.RemoteProtocolError("reset")) is False


async def test_generate_balasan_rekonsiliasi_setelah_502_ambigu(monkeypatch):
    """502 tanpa code bisa terjadi SETELAH bridge menyimpan balasan; client
    harus memakai balasan tersimpan dan tidak mengirim POST /generate kedua."""
    import core.bridge_client as bridge_client

    monkeypatch.setattr(bridge_client, "TRANSIENT_RETRY_DELAYS", (0.0, 0.0, 0.0))
    state = {"generate_calls": 0, "saved": False}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/generate"):
            state["generate_calls"] += 1
            state["saved"] = True  # server sempat persist sebelum proxy memutus
            return httpx.Response(502, text="Bad Gateway")
        if state["saved"]:
            return httpx.Response(
                200,
                json=[
                    {"id": "m1", "role": "user", "content": "halo"},
                    {"id": "m2", "role": "assistant", "content": "balasan tersimpan"},
                ],
            )
        return httpx.Response(
            200, json=[{"id": "m1", "role": "user", "content": "halo"}]
        )

    client = _make_client(handler)
    try:
        reply = await client.generate_balasan("chat_1", "Seika")
    finally:
        await client.tutup()

    assert reply == "balasan tersimpan"
    assert state["generate_calls"] == 1


async def test_generate_balasan_502_ambigu_tanpa_balasan_tersimpan_tidak_diretry(monkeypatch):
    import core.bridge_client as bridge_client

    monkeypatch.setattr(bridge_client, "TRANSIENT_RETRY_DELAYS", (0.0, 0.0, 0.0))
    state = {"generate_calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/generate"):
            state["generate_calls"] += 1
            return httpx.Response(502, text="Bad Gateway")
        return httpx.Response(
            200, json=[{"id": "m1", "role": "user", "content": "halo"}]
        )

    client = _make_client(handler)
    try:
        with pytest.raises(httpx.HTTPStatusError):
            await client.generate_balasan("chat_1", "Seika")
    finally:
        await client.tutup()

    assert state["generate_calls"] == 1


async def test_generate_balasan_error_bercoded_diretry(monkeypatch):
    import core.bridge_client as bridge_client

    monkeypatch.setattr(bridge_client, "TRANSIENT_RETRY_DELAYS", (0.0, 0.0, 0.0))
    state = {"generate_calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/generate"):
            state["generate_calls"] += 1
            if state["generate_calls"] == 1:
                # Error bridge bercoded: pasti terjadi sebelum pesan disimpan.
                return httpx.Response(
                    502,
                    json={
                        "detail": "Perchance generation error: fetch_failure",
                        "code": "fetch_failure",
                    },
                )
            return httpx.Response(
                200, json={"messages": [{"content": "balasan kedua"}]}
            )
        return httpx.Response(
            200, json=[{"id": "m1", "role": "user", "content": "halo"}]
        )

    client = _make_client(handler)
    try:
        reply = await client.generate_balasan("chat_1", "Seika")
    finally:
        await client.tutup()

    assert reply == "balasan kedua"
    assert state["generate_calls"] == 2


async def test_generate_balasan_connect_error_diretry(monkeypatch):
    import core.bridge_client as bridge_client

    monkeypatch.setattr(bridge_client, "TRANSIENT_RETRY_DELAYS", (0.0, 0.0, 0.0))
    state = {"generate_calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/generate"):
            state["generate_calls"] += 1
            if state["generate_calls"] == 1:
                raise httpx.ConnectError("bridge belum naik")
            return httpx.Response(
                200, json={"messages": [{"content": "balasan ulang"}]}
            )
        return httpx.Response(
            200, json=[{"id": "m1", "role": "user", "content": "halo"}]
        )

    client = _make_client(handler)
    try:
        reply = await client.generate_balasan("chat_1", "Seika")
    finally:
        await client.tutup()

    assert reply == "balasan ulang"
    assert state["generate_calls"] == 2


async def test_generate_balasan_read_timeout_tidak_diretry(monkeypatch):
    """Timeout di tengah request ambigu (server bisa saja sudah menyimpan);
    tidak boleh ada POST /generate kedua."""
    import core.bridge_client as bridge_client

    monkeypatch.setattr(bridge_client, "TRANSIENT_RETRY_DELAYS", (0.0, 0.0, 0.0))
    state = {"generate_calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/generate"):
            state["generate_calls"] += 1
            raise httpx.ReadTimeout("terlalu lama")
        return httpx.Response(
            200, json=[{"id": "m1", "role": "user", "content": "halo"}]
        )

    client = _make_client(handler)
    try:
        with pytest.raises(httpx.ReadTimeout):
            await client.generate_balasan("chat_1", "Seika")
    finally:
        await client.tutup()

    assert state["generate_calls"] == 1


async def test_connection_pool_limits_dan_tutup():
    client = PerchanceBridgeClient("http://bridge.test", max_connections=7, max_keepalive=3)
    pool = client.client._transport._pool
    assert pool._max_connections == 7
    assert pool._max_keepalive_connections == 3
    await client.tutup()
    assert client.client.is_closed
