import asyncio

import httpx
import pytest

import commands.replies as replies
from core.bridge_client import GenerationCancelled, PerchanceBridgeClient


def _sse_transport(events, on_request=None):
    def handler(request):
        if on_request:
            on_request(request)
        body = "".join(f"data: {e}\n\n" for e in events)
        return httpx.Response(
            200, text=body, headers={"content-type": "text/event-stream"}, request=request
        )

    return httpx.MockTransport(handler)


async def test_cancel_di_tengah_token():
    events = [
        '{"type":"token","text":"Hal"}',
        '{"type":"token","text":"o"}',
        '{"type":"done","messages":[{"content":"Halo"}]}',
    ]
    bridge = PerchanceBridgeClient("http://bridge.test", transport=_sse_transport(events))
    token = bridge.begin_generation("chat_1")
    seen = []

    async def on_token(text):
        seen.append(text)
        token.cancel()

    with pytest.raises(GenerationCancelled):
        await bridge.generate_balasan_stream(
            "chat_1", "Seika", on_token=on_token, token=token
        )
    assert seen == ["Hal"]
    bridge.end_generation("chat_1", token)


async def test_cancel_sebelum_token_pertama_dan_cancel_active():
    called = []
    bridge = PerchanceBridgeClient(
        "http://bridge.test",
        transport=_sse_transport([], on_request=lambda r: called.append(r)),
    )
    token = bridge.begin_generation("chat_1")
    assert bridge.cancel_active("chat_1") is True
    with pytest.raises(GenerationCancelled):
        await bridge.generate_balasan_stream("chat_1", "Seika", token=token)
    assert called == []


class _StallStream(httpx.AsyncByteStream):
    def __init__(self, started, release):
        self.started = started
        self.release = release

    async def __aiter__(self):
        self.started.set()
        await self.release.wait()
        yield b""

    async def aclose(self):
        return None


class _StallTransport(httpx.AsyncBaseTransport):
    def __init__(self, started, release, *, stream=False):
        self.started = started
        self.release = release
        self.stream = stream

    async def handle_async_request(self, request):
        if request.method == "GET":
            return httpx.Response(200, json=[], request=request)
        if self.stream:
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=_StallStream(self.started, self.release),
                request=request,
            )
        self.started.set()
        await self.release.wait()
        return httpx.Response(
            200, json={"messages": [{"content": "Halo"}]}, request=request
        )


async def test_cancel_saat_post_nonstream_macet():
    started = asyncio.Event()
    release = asyncio.Event()
    bridge = PerchanceBridgeClient(
        "http://bridge.test",
        transport=_StallTransport(started, release),
    )
    token = bridge.begin_generation("chat_1")
    task = asyncio.create_task(
        bridge.generate_balasan("chat_1", "Seika", token=token)
    )
    await asyncio.wait_for(started.wait(), timeout=1.0)
    token.cancel()
    with pytest.raises(GenerationCancelled):
        await asyncio.wait_for(task, timeout=1.0)
    bridge.end_generation("chat_1", token)


async def test_cancel_saat_stream_macet():
    started = asyncio.Event()
    release = asyncio.Event()
    bridge = PerchanceBridgeClient(
        "http://bridge.test",
        transport=_StallTransport(started, release, stream=True),
    )
    token = bridge.begin_generation("chat_1")
    task = asyncio.create_task(
        bridge.generate_balasan_stream("chat_1", "Seika", token=token)
    )
    await asyncio.wait_for(started.wait(), timeout=1.0)
    token.cancel()
    with pytest.raises(GenerationCancelled):
        await asyncio.wait_for(task, timeout=1.0)
    bridge.end_generation("chat_1", token)


async def test_regenerate_command_cancel_sebelum_lock(monkeypatch):
    calls = []
    edited = []

    async def fake_edit(bot, message, teks, **kw):
        edited.append(teks)

    monkeypatch.setattr(replies, "_edit_atau_kirim", fake_edit)

    class _Bridge:
        def cancel_active(self, chat_id):
            calls.append(("cancel", chat_id))
            return True

    class _Session:
        chat_id = "chat_1"

        async def regenerate_last(self, user, persona):
            calls.append(("regen",))
            return "baru"

    class _Lock:
        async def __aenter__(self):
            calls.append(("lock",))
            return self

        async def __aexit__(self, *a):
            return False

    class _Bot:
        bridge = _Bridge()
        session = _Session()
        turn_lock = _Lock()

    class _Msg:
        channel = object()

        async def reply(self, *a, **k):
            pass

    await replies.handle_regenerate(_Bot(), _Msg(), "Ayu", "")
    assert calls[:2] == [("cancel", "chat_1"), ("lock",)]
    assert edited == ["baru"]
