"""Uji perintah !bicara / !ajak: karakter sumber bicara secara terarah ke target."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from commands.talkto import handle_talkto_command


class FakeAuthor:
    def __init__(self, author_id, display_name):
        self.id = author_id
        self.display_name = display_name


class FakeDiscordMessage:
    def __init__(self, author, content, message_id=0):
        self.author = author
        self.content = content
        self.id = message_id
        self.replies = []

    async def reply(self, content=None, **kwargs):
        self.replies.append((content, kwargs))


class FakeChannel:
    def __init__(self):
        self.id = 555
        self.guild = object()


class FakeBot:
    def __init__(self, char_id, name, user_id):
        self.char_id = char_id
        self.card = {"name": name}
        self.user = SimpleNamespace(id=user_id)
        self.group = None
        self.received = []
        self.initiatives = []

    async def kirim_dan_balas(self, message, prompt, user_name, user_persona, **kwargs):
        self.received.append((message, prompt, user_name, user_persona, kwargs))


async def test_talkto_command_source_speaks_to_target(monkeypatch):
    from core.group import RPGroupCoordinator

    coordinator = RPGroupCoordinator(enabled=True)
    rena = FakeBot("rena", "Rena", 10)
    seika = FakeBot("seika", "Seika", 20)
    coordinator.register(rena)
    coordinator.register(seika)
    coordinator.bind_user(rena)
    coordinator.bind_user(seika)
    rena.group = coordinator
    seika.group = coordinator

    message = FakeDiscordMessage(
        FakeAuthor(99, "Ayu"), "!bicara rena ke seika", 1
    )
    message.channel = FakeChannel()

    await handle_talkto_command(
        rena, message, "!bicara", "rena ke seika", "Ayu", "",
        is_targeted=True, is_responder=True,
    )

    await asyncio.sleep(0)

    # Rena (sumber) harus memanggil kirim_dan_balas dengan prompt yang menyebut Seika.
    assert len(rena.received) == 1
    _, prompt, user_name, _, kwargs = rena.received[0]
    assert "Seika" in prompt
    assert user_name == "Ayu"
    assert kwargs["notify_group"] is True
    await coordinator.close()


async def test_talkto_command_uses_receiving_bot_as_source_when_unspecified(monkeypatch):
    from core.group import RPGroupCoordinator

    coordinator = RPGroupCoordinator(enabled=True)
    rena = FakeBot("rena", "Rena", 10)
    seika = FakeBot("seika", "Seika", 20)
    coordinator.register(rena)
    coordinator.register(seika)
    coordinator.bind_user(rena)
    coordinator.bind_user(seika)
    rena.group = coordinator
    seika.group = coordinator

    message = FakeDiscordMessage(
        FakeAuthor(99, "Ayu"), "!ajak ke seika", 1
    )
    message.channel = FakeChannel()

    # Rena adalah bot yang menerima perintah (dipanggil sebagai `bot`), jadi Rena sumber.
    await handle_talkto_command(
        rena, message, "!ajak", "ke seika", "Ayu", "",
        is_targeted=True, is_responder=True,
    )

    await asyncio.sleep(0)

    assert len(rena.received) == 1
    _, prompt, _, _, _ = rena.received[0]
    assert "Seika" in prompt
    await coordinator.close()


async def test_talkto_command_invalid_target_no_action(monkeypatch):
    from core.group import RPGroupCoordinator

    coordinator = RPGroupCoordinator(enabled=True)
    rena = FakeBot("rena", "Rena", 10)
    coordinator.register(rena)
    coordinator.bind_user(rena)
    rena.group = coordinator

    message = FakeDiscordMessage(
        FakeAuthor(99, "Ayu"), "!bicara rena ke tidakada", 1
    )
    message.channel = FakeChannel()

    result = await handle_talkto_command(
        rena, message, "!bicara", "rena ke tidakada", "Ayu", "",
        is_targeted=True, is_responder=True,
    )

    assert result is True  # command handled, but no valid target -> no action
    assert len(rena.received) == 0
    assert any("tidak ditemukan" in (r[0] or "") for r in message.replies)
    await coordinator.close()


async def test_talkto_command_mention_resolves_target(monkeypatch):
    from core.group import RPGroupCoordinator

    coordinator = RPGroupCoordinator(enabled=True)
    rena = FakeBot("rena", "Rena", 10)
    seika = FakeBot("seika", "Seika", 20)
    coordinator.register(rena)
    coordinator.register(seika)
    coordinator.bind_user(rena)
    coordinator.bind_user(seika)
    rena.group = coordinator
    seika.group = coordinator

    # Rena diurutkan bicara ke Seika lewat mention Discord <@20>.
    message = FakeDiscordMessage(
        FakeAuthor(99, "Ayu"), "!bicara rena ke <@20>", 1
    )
    message.channel = FakeChannel()

    await handle_talkto_command(
        rena, message, "!bicara", "rena ke <@20>", "Ayu", "",
        is_targeted=True, is_responder=True,
    )

    await asyncio.sleep(0)

    assert len(rena.received) == 1
    _, prompt, _, _, _ = rena.received[0]
    assert "Seika" in prompt
    await coordinator.close()
