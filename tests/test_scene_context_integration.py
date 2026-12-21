"""Tes Task 3: scene context konsisten dan shared dialogue history per channel."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import core.bot as bot_module
from core.bot import CharacterBot
from core.group import RPGroupCoordinator
from core.scene import SceneCoordinator, format_scene_context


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
    def __init__(self, channel_id: int = 901) -> None:
        self.id = channel_id

    def typing(self):
        return _Typing()


class _Message:
    def __init__(self, channel: _Channel) -> None:
        self.id = 2
        self.channel = channel
        self.author = SimpleNamespace(id=99, display_name="Ayu")
        self.replies = []

    async def reply(self, content=None, **kwargs):
        sent = _Sent(content, **kwargs)
        self.replies.append(sent)
        return sent


class _Session:
    async def ensure_ready(self, user_name, user_persona):
        return "chat_scene"


class _Bridge:
    def __init__(self) -> None:
        self.extra_instructions: list[str] = []

    async def kirim_pesan(self, chat_id, user_name, prompt_text):
        return None

    async def generate_balasan_stream(
        self, chat_id, char_name, extra_instruction="", on_token=None
    ):
        self.extra_instructions.append(extra_instruction)
        return "Halo dari karakter."

    async def generate_balasan(self, chat_id, char_name, extra_instruction=""):
        self.extra_instructions.append(extra_instruction)
        return "Halo dari karakter."


def _bot(
    char_id: str, name: str, group: RPGroupCoordinator, bridge: _Bridge, user_id: int = 10
):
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


def _setup(monkeypatch, channel_id: int = 901):
    monkeypatch.setattr(bot_module, "dialogue_length_instruction", lambda: "")
    scene = SceneCoordinator()
    coordinator = RPGroupCoordinator(enabled=True, scene=scene)
    channel = _Channel(channel_id)
    coordinator.set_scene(
        channel,
        location="Kafe Senja",
        time_of_day="malam",
        atmosphere="gerimis",
    )
    coordinator.push_scene_event(channel, "Lampu meja berkedip")
    coordinator.note_active_character(channel, "seika")
    return coordinator, channel


async def test_reactive_gets_scene_context(monkeypatch) -> None:
    coordinator, channel = _setup(monkeypatch)
    bridge = _Bridge()
    bot = _bot("seika", "Seika", coordinator, bridge)
    coordinator.register(bot)
    coordinator.bind_user(bot)

    await bot.kirim_dan_balas(_Message(channel), "Apa yang terjadi?", "Ayu", "")

    instruction = bridge.extra_instructions[-1]
    assert "[SCENE ADEGAN BERSAMA]" in instruction
    assert "Kafe Senja" in instruction
    assert "Lampu meja berkedip" in instruction
    await coordinator.close()


async def test_proactive_gets_scene_context(monkeypatch) -> None:
    coordinator, channel = _setup(monkeypatch)
    bridge = _Bridge()
    bot = _bot("seika", "Seika", coordinator, bridge)
    coordinator.register(bot)
    coordinator.bind_user(bot)

    await bot.generate_initiative(
        channel,
        _Message(channel),
        "Ayu",
        "",
        "[INISIATIF KARAKTER] Mulai topik.",
    )

    instruction = bridge.extra_instructions[-1]
    assert "[SCENE ADEGAN BERSAMA]" in instruction
    assert "Kafe Senja" in instruction
    assert "Lampu meja berkedip" in instruction
    await coordinator.close()


async def test_scene_context_consistency(monkeypatch) -> None:
    coordinator, channel = _setup(monkeypatch)
    reactive_bridge = _Bridge()
    proactive_bridge = _Bridge()
    reactive_bot = _bot("seika", "Seika", coordinator, reactive_bridge, user_id=10)
    proactive_bot = _bot("yume", "Yumenoki", coordinator, proactive_bridge, user_id=20)
    coordinator.register(reactive_bot)
    coordinator.register(proactive_bot)
    coordinator.bind_user(reactive_bot)
    coordinator.bind_user(proactive_bot)

    expected = coordinator.scene_context(channel)
    await reactive_bot.kirim_dan_balas(
        _Message(channel), "Halo", "Ayu", ""
    )
    await proactive_bot.generate_initiative(
        channel, _Message(channel), "Ayu", "", "[INISIATIF KARAKTER] Halo."
    )

    assert expected in reactive_bridge.extra_instructions[-1]
    assert expected in proactive_bridge.extra_instructions[-1]
    # Partisipasi berhasil menandai karakter aktif di scene. Ini perilaku yang
    # dimaksudkan: daftar aktif bertambah, tetapi metadata adegan (lokasi/waktu/
    # suasana/event) tidak berubah dan tidak terduplikasi.
    assert coordinator.scene.get(channel.id).active_characters == ["seika", "yume"]
    final_scene = coordinator.scene_context(channel)
    assert "Karakter aktif: seika, yume" in final_scene
    assert final_scene.count("Kafe Senja") == 1
    assert final_scene.count("Lampu meja berkedip") == 1

    # Partial scene fields tetap terformat; semua kosong menghasilkan "".
    coordinator.set_scene(channel, location="Perpustakaan", time_of_day="", atmosphere="")
    partial = coordinator.scene_context(channel)
    assert "Perpustakaan" in partial
    assert "[SCENE ADEGAN BERSAMA]" in partial
    assert format_scene_context({}) == ""
    await coordinator.close()


async def test_shared_dialogue_history_recorded_and_available(monkeypatch) -> None:
    coordinator, channel = _setup(monkeypatch)
    bridge_one = _Bridge()
    bridge_two = _Bridge()
    first = _bot("seika", "Seika", coordinator, bridge_one, user_id=10)
    second = _bot("yume", "Yumenoki", coordinator, bridge_two, user_id=20)
    coordinator.register(first)
    coordinator.register(second)
    coordinator.bind_user(first)
    coordinator.bind_user(second)

    await first.generate_initiative(
        channel,
        _Message(channel),
        "Ayu",
        "",
        "[INISIATIF KARAKTER] Ajak bicara.",
    )

    history = coordinator.shared_dialogue_history(channel)
    assert len(history) == 1
    assert history[0]["speaker"] == "Seika"
    assert "Halo dari karakter." in history[0]["text"]

    message = _Message(channel)
    await second.kirim_dan_balas(message, "Menanggapi Seika.", "Ayu", "")
    second_instruction = bridge_two.extra_instructions[-1]
    assert "Halo dari karakter." in second_instruction
    assert "RIWAYAT DIALOG BERSAMA" in second_instruction

    # Dialog history terpisah dari metadata scene.
    scene_text = coordinator.scene_context(channel)
    assert "Halo dari karakter." not in scene_text
    assert "events" in coordinator.scene.get(channel.id).as_dict()
    await coordinator.close()
