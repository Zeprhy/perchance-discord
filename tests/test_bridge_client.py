import base64
import json

import httpx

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
