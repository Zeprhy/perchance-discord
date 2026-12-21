"""Tes Task 4: InteractionContext immutable dan tag identitas pembicara/penerima."""
from __future__ import annotations

import asyncio
from dataclasses import FrozenInstanceError
from types import SimpleNamespace

import pytest

import core.bot as bot_module
from core import config as core_config
from core.bot import CharacterBot, InteractionContext
from core.group import RPGroupCoordinator
from core.scene import SceneCoordinator


class _Typing:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class _Sent:
    def __init__(self, content=None, **kwargs):
        self.content = content
        self.kwargs = kwargs

    async def edit(self, content=None, **kwargs):
        self.content = content

    async def delete(self):
        return None


class _Channel:
    def __init__(self, channel_id: int) -> None:
        self.id = channel_id

    def typing(self):
        return _Typing()


class _Message:
    def __init__(self, channel: _Channel) -> None:
        self.id = 5
        self.channel = channel
        self.author = SimpleNamespace(id=99, display_name="Ayu")
        self.replies = []

    async def reply(self, content=None, **kwargs):
        sent = _Sent(content, **kwargs)
        self.replies.append(sent)
        return sent


class _Session:
    async def ensure_ready(self, user_name, user_persona):
        return "chat_identity"


class _Bridge:
    def __init__(self) -> None:
        self.extra_instructions: list[str] = []
        self.sent_user_messages: list[tuple] = []

    async def kirim_pesan(self, chat_id, user_name, prompt_text):
        self.sent_user_messages.append((chat_id, user_name, prompt_text))
        return None

    async def generate_balasan_stream(
        self, chat_id, char_name, extra_instruction="", on_token=None
    ):
        self.extra_instructions.append(extra_instruction)
        return "Balasan."

    async def generate_balasan(self, chat_id, char_name, extra_instruction=""):
        self.extra_instructions.append(extra_instruction)
        return "Balasan."


def _bot(
    char_id: str,
    name: str,
    group: RPGroupCoordinator,
    bridge: _Bridge,
    user_id: int,
) -> CharacterBot:
    bot = object.__new__(CharacterBot)
    bot.char_id = char_id
    bot.card = {"name": name}
    bot.bridge = bridge
    bot.session = _Session()
    bot.group = group
    bot.turn_lock = asyncio.Lock()
    bot._connection = SimpleNamespace(user=SimpleNamespace(id=user_id))
    bot._last_reply_messages = {}
    bot._active_views = {}
    return bot


def _setup(monkeypatch, channel_id: int = 601):
    monkeypatch.setattr(bot_module, "dialogue_length_instruction", lambda: "")
    coordinator = RPGroupCoordinator(enabled=True, scene=SceneCoordinator())
    channel = _Channel(channel_id)
    coordinator.set_scene(channel, location="Kafe", time_of_day="malam")
    return coordinator, channel


async def test_speaker_tag_correct(monkeypatch) -> None:
    coordinator, channel = _setup(monkeypatch)
    bridge = _Bridge()
    bot = _bot("seika", "Seika", coordinator, bridge, 10)
    coordinator.register(bot)
    coordinator.bind_user(bot)

    await bot.kirim_dan_balas(_Message(channel), "Halo", "Ayu", "")

    instruction = bridge.extra_instructions[-1]
    assert "[SPEAKER: Seika]" in instruction
    assert "Kamu adalah Seika" in instruction
    ctx = bot._build_interaction_context(
        bot, "Ayu", coordinator.scene_context(channel), "", "ingatan pribadi Seika"
    )
    assert ctx.speaker_tag == "[SPEAKER: Seika]"
    assert ctx.resolve_placeholders("{{char}} menyapa {{user}}") == "Seika menyapa Ayu"
    await coordinator.close()


async def test_recipient_tag_correct(monkeypatch) -> None:
    coordinator, channel = _setup(monkeypatch)
    bridge = _Bridge()
    bot = _bot("seika", "Seika", coordinator, bridge, 10)
    yume = _bot("yume", "Yumenoki", coordinator, _Bridge(), 20)
    coordinator.register(bot)
    coordinator.register(yume)
    coordinator.bind_user(bot)
    coordinator.bind_user(yume)

    await bot.kirim_dan_balas(_Message(channel), "Halo", "Ayu", "")
    assert "[RECIPIENT: Ayu]" in bridge.extra_instructions[-1]

    ctx = bot._build_interaction_context(
        bot, yume, coordinator.scene_context(channel), "", ""
    )
    assert ctx.recipient_tag == "[RECIPIENT: Yumenoki]"
    assert ctx.resolve_placeholders("{{char}} -> {{user}}") == "Seika -> Yumenoki"
    assert "[RECIPIENT: Yumenoki]" in ctx.prompt_block()
    await coordinator.close()


async def test_no_cross_identity(monkeypatch) -> None:
    coordinator, channel = _setup(monkeypatch)
    bot = _bot("seika", "Seika", coordinator, _Bridge(), 10)
    yume = _bot("yume", "Yumenoki", coordinator, _Bridge(), 20)
    rena = _bot("rena", "Rena", coordinator, _Bridge(), 30)
    coordinator.register(bot)
    coordinator.register(yume)
    coordinator.register(rena)
    coordinator.bind_user(bot)
    coordinator.bind_user(yume)
    coordinator.bind_user(rena)

    first = bot._build_interaction_context(
        bot, yume, coordinator.scene_context(channel), "", "konteks Seika"
    )
    second = bot._build_interaction_context(
        bot, rena, coordinator.scene_context(channel), "", "konteks Seika"
    )

    assert "Yumenoki" in first.prompt_block()
    assert "Yumenoki" not in second.prompt_block()
    assert "[RECIPIENT: Rena]" in second.prompt_block()
    assert first.recipient == "Yumenoki"
    assert second.recipient == "Rena"
    with pytest.raises(FrozenInstanceError):
        second.recipient = "Yumenoki"  # type: ignore[misc]
    await coordinator.close()


async def test_immutable_context_per_channel(monkeypatch) -> None:
    monkeypatch.setattr(bot_module, "dialogue_length_instruction", lambda: "")
    coordinator = RPGroupCoordinator(enabled=True, scene=SceneCoordinator())
    channel_a = _Channel(701)
    channel_b = _Channel(702)
    coordinator.set_scene(channel_a, location="Kafe A")
    coordinator.set_scene(channel_b, location="Pantai B")
    coordinator.record_shared_dialogue(channel_a, "Rena", "Dialog khusus channel A")
    coordinator.record_shared_dialogue(channel_b, "Yume", "Dialog khusus channel B")

    bot = _bot("seika", "Seika", coordinator, _Bridge(), 10)
    coordinator.register(bot)
    coordinator.bind_user(bot)
    ctx_a = bot._build_interaction_context(
        bot,
        "Ayu",
        coordinator.scene_context(channel_a),
        coordinator.shared_dialogue_history(channel_a),
        "personal A",
        channel=channel_a,
    )
    ctx_b = bot._build_interaction_context(
        bot,
        "Ayu",
        coordinator.scene_context(channel_b),
        coordinator.shared_dialogue_history(channel_b),
        "personal B",
        channel=channel_b,
    )

    prompt_a = ctx_a.prompt_block()
    prompt_b = ctx_b.prompt_block()
    assert "Kafe A" in prompt_a and "Pantai B" not in prompt_a
    assert "Dialog khusus channel A" in prompt_a
    assert "Dialog khusus channel B" not in prompt_a
    assert "Pantai B" in prompt_b and "Kafe A" not in prompt_b
    assert "Dialog khusus channel B" in prompt_b
    assert "Dialog khusus channel A" not in prompt_b
    assert isinstance(ctx_a, InteractionContext)
    assert not hasattr(coordinator, "current_pair")
    with pytest.raises(FrozenInstanceError):
        ctx_a.scene_context = "ubah"  # type: ignore[misc]

    # Config identity check dapat dimatikan untuk debugging.
    assert isinstance(core_config.CHARACTER_IDENTITY_CHECK, bool)
    monkeypatch.setattr(core_config, "CHARACTER_IDENTITY_CHECK", False)
    disabled = bot._build_interaction_context(
        bot, "Ayu", "", "", "", channel=channel_a
    )
    assert "Hanya tulis dialog" not in disabled.prompt_block()
    monkeypatch.setattr(core_config, "CHARACTER_IDENTITY_CHECK", True)
    await coordinator.close()


async def test_pair_reply_dedicated_pipeline_own_pov_and_history(monkeypatch) -> None:
    coordinator, channel = _setup(monkeypatch, 603)
    bridge = _Bridge()
    seika = _bot("seika", "Seika", coordinator, _Bridge(), 10)
    yume = _bot("yume", "Yumenoki", coordinator, bridge, 20)
    coordinator.register(seika)
    coordinator.register(yume)
    coordinator.bind_user(seika)
    coordinator.bind_user(yume)
    coordinator.record_shared_dialogue(channel, "Seika", "Halo Yumenoki", "seika")

    reply = await yume.generate_pair_reply(
        channel=channel,
        message=_Message(channel),
        source_bot=seika,
        source_text="Halo Yumenoki",
        user_name="Ayu",
        user_persona="",
        prompt='[REAKSI KARAKTER LAIN: Seika berkata "Halo Yumenoki".]',
        scene_context=coordinator.scene_context(channel),
        shared_history=coordinator.shared_dialogue_history(channel),
        group_depth=1,
        group_visited=frozenset({"seika"}),
    )

    assert reply == "Balasan."
    # Pipeline pasangan tidak mengirim dialog karakter sebagai pesan user palsu.
    assert bridge.sent_user_messages == []
    instruction = bridge.extra_instructions[-1]
    assert "[SPEAKER: Yumenoki]" in instruction
    assert "[RECIPIENT: Seika]" in instruction
    assert "Kafe" in instruction
    assert "Halo Yumenoki" in instruction
    assert "RIWAYAT DIALOG BERSAMA" in instruction
    history = coordinator.shared_dialogue_history(channel)
    assert history[-1]["speaker"] == "Yumenoki"
    assert "Balasan." in history[-1]["text"]
    await coordinator.close()
