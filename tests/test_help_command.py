"""Regression tests untuk command !help setelah fix dynamic is_responder."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Optional
from unittest.mock import AsyncMock

import discord
import pytest

from commands.router import handle_feature_command
from commands.session_commands import handle_help
from core.routing import choose_responder, parse_command


class FakeAuthor:
    def __init__(self, author_id: int, display_name: str, bot: bool = False):
        self.id = author_id
        self.display_name = display_name
        self.bot = bot


class FakeDiscordMessage:
    def __init__(
        self,
        author: FakeAuthor,
        content: str,
        message_id: int = 0,
        mentions: list[Any] | None = None,
        reference: Any = None,
    ):
        self.author = author
        self.content = content
        self.id = message_id
        self.mentions = mentions or []
        self.reference = reference
        self.channel = SimpleNamespace(id=123, guild=SimpleNamespace(id=456))
        self.replies: list[tuple[Any, dict]] = []

    async def reply(self, content=None, **kwargs):
        self.replies.append((content, kwargs))


class FakeUser:
    def __init__(self, user_id: int, bot: bool = True):
        self.id = user_id
        self.bot = bot


class FakeBotForHelp:
    """Simplified CharacterBot mock untuk menguji jalur !help."""

    def __init__(
        self,
        char_id: str,
        name: str,
        user_id: int,
        is_primary: bool = False,
    ):
        self.char_id = char_id
        self.card = {"name": name}
        self.user = FakeUser(user_id)
        self.is_primary = is_primary
        self.group = None
        self.route_reactive_called = False

    def is_responder(
        self, message: discord.Message, ref_msg: Optional[discord.Message] = None
    ) -> bool:
        from core.routing import choose_responder

        if self.user is None:
            return False

        bot_mentions = [
            u.id for u in message.mentions if getattr(u, "bot", False)
        ]
        ref_is_bot = isinstance(ref_msg, discord.Message) and bool(
            getattr(ref_msg.author, "bot", False)
        )
        ref_author_id = ref_msg.author.id if ref_is_bot else None

        return choose_responder(
            is_self_primary=self.is_primary,
            is_dm=isinstance(message.channel, discord.DMChannel),
            self_id=self.user.id,
            bot_mention_ids=bot_mentions,
            ref_author_id=ref_author_id,
            ref_is_bot=ref_is_bot,
        )

    async def route_reactive(self, message, receiving_bot):
        self.route_reactive_called = True
        return None


def test_parse_command_extracts_help():
    assert parse_command("!help") == ("!help", "")
    assert parse_command("!help category") == ("!help", "category")
    assert parse_command("<@123> !help") == ("!help", "")
    assert parse_command("hello") is None


def test_handle_help_sends_embed():
    message = FakeDiscordMessage(FakeAuthor(1, "User"), "!help")

    asyncio.run(handle_help(message))

    assert len(message.replies) == 1
    content, kwargs = message.replies[0]
    assert "embed" in kwargs


def test_help_via_feature_command_with_responder():
    """!help harus menghasilkan embed ketika bot adalah responder."""
    bot = FakeBotForHelp("rena", "Rena", 100, is_primary=True)
    message = FakeDiscordMessage(FakeAuthor(1, "User"), "!help")

    result = asyncio.run(
        handle_feature_command(
            bot=bot,
            message=message,
            cmd="!help",
            arg="",
            user_name="Ayu",
            user_persona="",
            is_targeted=False,
            is_responder=True,
        )
    )

    assert result is True
    assert len(message.replies) == 1
    assert "embed" in message.replies[0][1]


def test_help_via_feature_command_without_responder():
    """!help tidak mengirim embed ketika bot bukan responder."""
    bot = FakeBotForHelp("seika", "Seika", 200, is_primary=False)
    message = FakeDiscordMessage(FakeAuthor(1, "User"), "!help")

    result = asyncio.run(
        handle_feature_command(
            bot=bot,
            message=message,
            cmd="!help",
            arg="",
            user_name="Ayu",
            user_persona="",
            is_targeted=False,
            is_responder=False,
        )
    )

    # handle_feature_command returns True (command dianggap "handled")
    assert result is True
    # Tapi tidak ada embed yang dikirim karena is_responder=False
    assert len(message.replies) == 0


def test_only_one_responder_sends_help():
    """Ketika dua bot menerima !help, hanya responder yang mengirim embed."""
    # Bot primary (Rena) dan non-primary (Seika)
    rena = FakeBotForHelp("rena", "Rena", 100, is_primary=True)
    seika = FakeBotForHelp("seika", "Seika", 200, is_primary=False)

    # Message !help tanpa mention, tanpa reply, tanpa DM
    message_content = "!help"

    # Rena is responder (primary), Seika is not
    assert rena.is_responder(
        FakeDiscordMessage(FakeAuthor(1, "User"), message_content)
    )
    assert not seika.is_responder(
        FakeDiscordMessage(FakeAuthor(1, "User"), message_content)
    )

    # Rena sends embed
    msg_for_rena = FakeDiscordMessage(FakeAuthor(1, "User"), message_content)
    asyncio.run(
        handle_feature_command(
            bot=rena,
            message=msg_for_rena,
            cmd="!help",
            arg="",
            user_name="Ayu",
            user_persona="",
            is_targeted=False,
            is_responder=True,
        )
    )
    assert len(msg_for_rena.replies) == 1

    # Seika does NOT send embed
    msg_for_seika = FakeDiscordMessage(FakeAuthor(1, "User"), message_content)
    asyncio.run(
        handle_feature_command(
            bot=seika,
            message=msg_for_seika,
            cmd="!help",
            arg="",
            user_name="Ayu",
            user_persona="",
            is_targeted=False,
            is_responder=False,
        )
    )
    assert len(msg_for_seika.replies) == 0


def test_mentioned_bot_is_responder():
    """Bot yang di-mention dalam !help adalah responder tunggal."""
    rena = FakeBotForHelp("rena", "Rena", 100, is_primary=True)
    seika = FakeBotForHelp("seika", "Seika", 200, is_primary=False)

    # Message yang mention Seika
    mention_seika = FakeUser(200, bot=True)
    message = FakeDiscordMessage(
        FakeAuthor(1, "User"),
        f"<@{seika.user.id}> !help",
        mentions=[mention_seika],
    )

    # Seika adalah responder, Rena bukan
    assert seika.is_responder(message)
    assert not rena.is_responder(message)


def test_help_does_not_trigger_reactive_routing():
    """!help tidak boleh masuk ke reactive routing atau RP generation."""
    from unittest.mock import AsyncMock, patch

    bot = FakeBotForHelp("rena", "Rena", 100, is_primary=True)
    bot.route_reactive = AsyncMock(return_value=None)

    message = FakeDiscordMessage(FakeAuthor(1, "User"), "!help")

    # Simulasi alur on_message untuk !help
    parsed = parse_command(message.content)
    assert parsed is not None
    cmd, cmd_arg = parsed

    ref_msg: discord.Message | None = None
    if message.reference is not None:
        resolved = getattr(message.reference, "resolved", None)
        if resolved is None:
            cached = getattr(message.reference, "cached_message", None)
            if isinstance(cached, discord.Message):
                ref_msg = cached

    is_responder = bot.is_responder(message, ref_msg)

    handled = asyncio.run(
        handle_feature_command(
            bot=bot,
            message=message,
            cmd=cmd,
            arg=cmd_arg,
            user_name="Ayu",
            user_persona="",
            is_targeted=False,
            is_responder=is_responder,
        )
    )

    assert handled is True
    # !help sudah ditangani; route_reactive tidak boleh dipanggil
    bot.route_reactive.assert_not_awaited()
    assert len(message.replies) == 1


def test_dm_both_bots_are_responder():
    """Dalam DM, bot yang menerima pesan selalu responder."""
    rena = FakeBotForHelp("rena", "Rena", 100, is_primary=True)
    seika = FakeBotForHelp("seika", "Seika", 200, is_primary=False)

    # DM channel (guild = None)
    dm_message = FakeDiscordMessage(FakeAuthor(1, "User"), "!help")
    dm_message.channel = SimpleNamespace(id=123, guild=None)

    # Dalam DM, bot yang menerima pesan adalah responder
    # (keduanya adalah responder di DM masing-masing)
    assert choose_responder(
        is_self_primary=rena.is_primary,
        is_dm=True,
        self_id=rena.user.id,
        bot_mention_ids=[],
    )
    assert choose_responder(
        is_self_primary=seika.is_primary,
        is_dm=True,
        self_id=seika.user.id,
        bot_mention_ids=[],
    )


def test_other_commands_still_work():
    """Command fitur lain tidak mengalami regresi."""
    bot = FakeBotForHelp("rena", "Rena", 100, is_primary=True)

    # !persona masih diproses
    message = FakeDiscordMessage(FakeAuthor(1, "User"), "!persona")
    result = asyncio.run(
        handle_feature_command(
            bot=bot,
            message=message,
            cmd="!persona",
            arg="",
            user_name="Ayu",
            user_persona="Test persona",
            is_targeted=False,
            is_responder=True,
        )
    )
    assert result is True
    # !persona dengan arg kosong mengirim embed info persona
    assert len(message.replies) == 1

    # !lang masih diproses (global command)
    message_lang = FakeDiscordMessage(FakeAuthor(1, "User"), "!lang")
    result_lang = asyncio.run(
        handle_feature_command(
            bot=bot,
            message=message_lang,
            cmd="!lang",
            arg="",
            user_name="Ayu",
            user_persona="Test persona",
            is_targeted=False,
            is_responder=True,
        )
    )
    assert result_lang is True


def test_help_with_leading_mention():
    """!help dengan mention leading tetap terdeteksi sebagai command."""
    rena = FakeBotForHelp("rena", "Rena", 100, is_primary=True)

    # `<@100> !help` — mention di awal, command di belakang
    content = f"<@{rena.user.id}> !help"
    parsed = parse_command(content)
    assert parsed == ("!help", "")

    # Rena adalah responder (mention + primary)
    mention_rena = FakeUser(100, bot=True)
    message = FakeDiscordMessage(
        FakeAuthor(1, "User"), content, mentions=[mention_rena]
    )
    assert rena.is_responder(message)


def test_primary_bot_is_responder_without_mention():
    """Bot primary adalah responder untuk command tanpa mention."""
    rena = FakeBotForHelp("rena", "Rena", 100, is_primary=True)
    seika = FakeBotForHelp("seika", "Seika", 200, is_primary=False)

    # Tanpa mention, hanya primary yang responder
    message = FakeDiscordMessage(FakeAuthor(1, "User"), "!help")
    assert rena.is_responder(message)
    assert not seika.is_responder(message)
