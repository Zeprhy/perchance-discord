from types import SimpleNamespace

import httpx
import pytest

import core.bot as bot_module
from core.bot import CharacterBot


def _http_error(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "http://bridge.test/x")
    response = httpx.Response(status, request=request, json={"detail": "err"})
    return httpx.HTTPStatusError(f"HTTP {status}", request=request, response=response)


def _dummy_bot(bridge, session=None):
    bot = object.__new__(CharacterBot)
    bot.card = {"name": "Seika"}
    bot.bridge = bridge
    bot.session = session
    return bot


class RetryBridge:
    def __init__(self, generate_outcomes):
        self.generate_outcomes = list(generate_outcomes)
        self.generate_calls = 0
        self.posts = []

    async def kirim_pesan(self, chat_id, user_name, prompt_text):
        self.posts.append((chat_id, user_name, prompt_text))

    async def generate_balasan(self, chat_id, char_name):
        self.generate_calls += 1
        outcome = self.generate_outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class RecoverSession:
    def __init__(self):
        self.recover_calls = []

    async def recover_after_404(self, user_name, user_persona):
        self.recover_calls.append((user_name, user_persona))
        return "chat_baru"


async def test_generate_retry_mengulang_429_saja(monkeypatch):
    slept = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(bot_module, "asyncio", SimpleNamespace(sleep=fake_sleep))
    bridge = RetryBridge([_http_error(429), _http_error(429), "halo"])
    bot = _dummy_bot(bridge)

    result = await CharacterBot._generate_retry(bot, "chat_1")

    assert result == "halo"
    assert bridge.generate_calls == 3
    assert slept == [2, 5]


async def test_generate_retry_tidak_mengulang_503_karena_bisa_dobel(monkeypatch):
    slept = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(bot_module, "asyncio", SimpleNamespace(sleep=fake_sleep))
    bridge = RetryBridge([_http_error(503), "tidak boleh dipakai"])
    bot = _dummy_bot(bridge)

    with pytest.raises(httpx.HTTPStatusError) as exc_info:
        await CharacterBot._generate_retry(bot, "chat_1")

    assert exc_info.value.response.status_code == 503
    assert bridge.generate_calls == 1
    assert slept == []


async def test_generate_retry_tidak_mengulang_400(monkeypatch):
    slept = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(bot_module, "asyncio", SimpleNamespace(sleep=fake_sleep))
    bridge = RetryBridge([_http_error(400)])
    bot = _dummy_bot(bridge)

    with pytest.raises(httpx.HTTPStatusError) as exc_info:
        await CharacterBot._generate_retry(bot, "chat_1")

    assert exc_info.value.response.status_code == 400
    assert bridge.generate_calls == 1
    assert slept == []


async def test_kirim_pesan_retry_tidak_mengulang_connect_error(monkeypatch):
    slept = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(bot_module, "asyncio", SimpleNamespace(sleep=fake_sleep))

    class ConnectBridge:
        def __init__(self):
            self.calls = 0

        async def kirim_pesan(self, chat_id, user_name, prompt_text):
            self.calls += 1
            raise httpx.ConnectError("putus")

    bridge = ConnectBridge()
    bot = _dummy_bot(bridge)

    with pytest.raises(httpx.ConnectError):
        await CharacterBot._kirim_pesan_retry(bot, "chat_1", "Ayu", "halo")

    assert bridge.calls == 1
    assert slept == []


async def test_kirim_dan_generate_404_recover_dan_kirim_ulang():
    bridge = RetryBridge([_http_error(404), "balasan baru"])
    session = RecoverSession()
    bot = _dummy_bot(bridge, session)

    result = await CharacterBot._kirim_dan_generate(
        bot, "chat_lama", "Ayu", "cewek ramah", "pesan penting"
    )

    assert result == "balasan baru"
    assert session.recover_calls == [("Ayu", "cewek ramah")]
    assert bridge.posts == [
        ("chat_lama", "Ayu", "pesan penting"),
        ("chat_baru", "Ayu", "pesan penting"),
    ]
    assert bridge.generate_calls == 2
