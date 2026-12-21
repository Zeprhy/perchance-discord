"""Regression tests untuk diagnostic instrumentation 7 bagian routing.

Setiap test memeriksa bahwa sebuah logger.debug() dipanggil pada titik
instrumentasi yang sesuai. Saat kode instrumentation belum ada, test
harus GAGAL (RED). Setelah kode instrumentation ditambahkan, test lolos
(GREEN). Instrumentasi tidak boleh mengubah hasil routing.
"""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

from core.group import RPGroupCoordinator


# =========================================================
# Fake message / bot helpers
# =========================================================


class FakeAuthor:
    def __init__(self, author_id, display_name, is_bot=False):
        self.id = author_id
        self.display_name = display_name
        self.bot = is_bot


class FakeMention:
    def __init__(self, author_id, is_bot=False):
        self.id = author_id
        self.bot = is_bot


class _FakeDiscordMessage:
    """Message strukture minimal untuk on_message/resolve_primary_addressee."""

    def __init__(self, author, content, message_id=1, mentions=None):
        self.author = author
        self.content = content
        self.id = message_id
        self.mentions = mentions or []
        self.raw_mentions = [getattr(m, "id", None) for m in self.mentions]
        self.reference = None
        self.channel = SimpleNamespace(id=555)


class _FakeBot:
    """CharacterBot strukture minimal (char_id, card, user, group)."""

    def __init__(self, char_id, name, user_id):
        self.char_id = char_id
        self.card = {"name": name}
        self.user = SimpleNamespace(id=user_id)
        self.group = None


def _make_coordinator():
    """Membuat coordinator dengan dua bot ber-char_id canonical."""
    coordinator = RPGroupCoordinator(enabled=True, cooldown=0)
    rena = _FakeBot("Rena Oomiya.card", "Rena Oomiya", 10)
    seika = _FakeBot("Yumenoki Seika.card", "Yumenoki Seika", 20)
    coordinator.register(rena)
    coordinator.register(seika)
    coordinator.bind_user(rena)
    coordinator.bind_user(seika)
    return coordinator, rena, seika


# =========================================================
# A. User Binding
# =========================================================


def test_bind_user_logs_debug(caplog):
    """bind_user menghasilkan debug log: bot name, canonical char_id, user_id fingerprint."""
    coordinator = RPGroupCoordinator(enabled=True, cooldown=0)
    rena = _FakeBot("Rena Oomiya.card", "Rena Oomiya", 10)
    coordinator.register(rena)
    with caplog.at_level(logging.DEBUG, "core.group"):
        coordinator.bind_user(rena)
    assert "BIND_USER" in caplog.text
    assert "Rena Oomiya" in caplog.text
    assert "Rena Oomiya.card" in caplog.text
    # user_id fingerprint (last 4 digits, not raw Discord snowflake)
    assert "10" in caplog.text


# =========================================================
# C. Mention Lookup
# =========================================================


def test_mention_lookup_found_logs_debug(caplog):
    """Mention lookup ditemukan di _user_to_char: catat mention_id dan hasil mapping."""
    coordinator, rena, seika = _make_coordinator()
    # Simulasi _user_to_char sudah terisi: mention 20 → Seika char_id
    coordinator._user_to_char[20] = seika.char_id

    msg = _FakeDiscordMessage(
        FakeAuthor(999, "User", is_bot=False),
        "<@20> halo",
        message_id=1,
        mentions=[FakeMention(20, is_bot=True)],
    )

    with caplog.at_level(logging.DEBUG, "core.group"):
        result = coordinator.resolve_primary_addressee(msg, receiving_bot=seika)

    assert result == seika.char_id
    assert "MENTION_LOOKUP" in caplog.text
    assert "20" in caplog.text
    assert "Yumenoki Seika.card" in caplog.text
    assert "found" in caplog.text.lower()


def test_mention_lookup_not_found_logs_debug(caplog):
    """Mention lookup TIDAK ditemukan di _user_to_char: catat status 'not found'."""
    coordinator, rena, seika = _make_coordinator()
    # _user_to_char sudah terisi lewat bind_user; kosongkan untuk uji not-found
    coordinator._user_to_char.clear()
    # Pastikan channel bukan DM agar priority 3 tidak aktif
    msg = _FakeDiscordMessage(
        FakeAuthor(999, "User", is_bot=False),
        "<@20> halo",
        message_id=1,
        mentions=[FakeMention(20, is_bot=True)],
    )
    msg.channel.guild = object()  # Bukan DM, agar priority 3 tidak aktif

    with caplog.at_level(logging.DEBUG, "core.group"):
        result = coordinator.resolve_primary_addressee(msg, receiving_bot=seika)

    assert result is None
    assert "MENTION_LOOKUP" in caplog.text
    assert "20" in caplog.text
    assert "not found" in caplog.text.lower()


# =========================================================
# D. Resolver Result
# =========================================================


def test_resolver_result_logs_priority_and_char_id(caplog):
    """Resolver mencatat priority level dan char_id hasil resolusi."""
    coordinator, rena, seika = _make_coordinator()
    coordinator._user_to_char[20] = rena.char_id  # Mention maps to Rena

    msg = _FakeDiscordMessage(
        FakeAuthor(999, "User", is_bot=False),
        "<@20> halo",
        message_id=1,
        mentions=[FakeMention(20, is_bot=True)],
    )

    with caplog.at_level(logging.DEBUG, "core.group"):
        result = coordinator.resolve_primary_addressee(msg, receiving_bot=seika)

    assert result == rena.char_id
    assert "RESOLVER" in caplog.text
    assert "priority" in caplog.text.lower()
    assert rena.char_id in caplog.text


def test_resolver_no_addressee_logs_debug(caplog):
    """Resolver tidak menemukan addressee: catat priority 5 + alasan None."""
    coordinator, rena, seika = _make_coordinator()
    # Pastikan channel bukan DM agar priority 3 tidak aktif
    msg = _FakeDiscordMessage(
        FakeAuthor(999, "User", is_bot=False),
        "Halo semua",
        message_id=1,
    )
    msg.channel.guild = object()  # Bukan DM

    with caplog.at_level(logging.DEBUG, "core.group"):
        result = coordinator.resolve_primary_addressee(msg, receiving_bot=seika)

    assert result is None
    assert "RESOLVER" in caplog.text
    assert "none" in caplog.text.lower()


# =========================================================
# E. Bot Registry Selection
# =========================================================


def test_bot_registry_selection_logs_debug(caplog):
    """Bot registry selection mencatat char_id yang diminta dan bot ditemukan."""
    coordinator, rena, seika = _make_coordinator()

    with caplog.at_level(logging.DEBUG, "core.group"):
        bot = coordinator.get_bot(rena.char_id)

    assert bot is not None
    assert bot.char_id == rena.char_id
    assert "REGISTRY" in caplog.text


def test_bot_registry_not_found_logs_debug(caplog):
    """Registry tidak menemukan bot: catat char_id yang diminta + status not found."""
    coordinator, rena, seika = _make_coordinator()

    with caplog.at_level(logging.DEBUG, "core.group"):
        bot = coordinator.get_bot("NonExistentCharacter.card")

    assert bot is None
    assert "REGISTRY" in caplog.text
    assert "not found" in caplog.text.lower()


# =========================================================
# B. Message Reception (on_message)
# =========================================================


async def test_on_message_reception_logs_debug(caplog):
    """on_message menghasilkan debug log: message_id, receiving bot, mentions."""
    import core.bot as bot_module
    from core.bot import CharacterBot

    bot = object.__new__(CharacterBot)
    bot.char_id = "Rena Oomiya.card"
    bot.card = {"name": "Rena Oomiya"}
    bot.group = None
    # _connection.user is the discord.Client user property backing store
    bot._connection = SimpleNamespace(user=SimpleNamespace(id=10))

    msg = _FakeDiscordMessage(
        FakeAuthor(999, "User", is_bot=False),
        "Halo",
        message_id=998877,
        mentions=[FakeMention(20, is_bot=True)],
    )

    with caplog.at_level(logging.DEBUG, "core.bot"):
        await bot.on_message(msg)

    assert "MSG_RECEIVED" in caplog.text
    assert "Rena Oomiya" in caplog.text
    assert "8877" in caplog.text  # redacted msg id fragment
    assert "20" in caplog.text  # mentioned id


# =========================================================
# F/G. Generation Identity & Discord Send (kirim_dan_balas)
# =========================================================


class _TypingAsync:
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
    def __init__(self, channel_id=555, is_dm=False):
        self.id = channel_id
        self.guild = None if is_dm else object()

    def typing(self):
        return _TypingAsync()


class _Message:
    def __init__(self, channel_id=555):
        self.id = 5
        self.channel = _Channel(channel_id)
        self.author = SimpleNamespace(id=99, display_name="Ayu")
        self.replies = []

    async def reply(self, content=None, **kwargs):
        sent = _Sent(content, **kwargs)
        self.replies.append(sent)
        return sent


class _Bridge:
    def __init__(self):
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


class _Session:
    async def ensure_ready(self, user_name, user_persona):
        return "chat_identity"


def _bot(char_id, name, group, bridge, user_id):
    from core.bot import CharacterBot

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


async def _setup_kirim_balas():
    from core.scene import SceneCoordinator

    coordinator = RPGroupCoordinator(enabled=True, scene=SceneCoordinator())
    channel = _Channel(601)
    coordinator.set_scene(channel, location="Kafe", time_of_day="malam")
    return coordinator, channel


async def test_generation_identity_logs_debug(caplog):
    """Generation identity mencatat owner, speaker char_id, session fingerprint."""
    coordinator, channel = await _setup_kirim_balas()
    bridge = _Bridge()
    bot = _bot("seika", "Yumenoki Seika", coordinator, bridge, 10)
    coordinator.register(bot)
    coordinator.bind_user(bot)

    msg = _Message(channel.id)
    with caplog.at_level(logging.DEBUG, "core.bot"):
        await bot.kirim_dan_balas(msg, "Halo", "Ayu", "")

    assert "GEN_IDENTITY" in caplog.text or "GEN" in caplog.text
    assert "Yumenoki Seika" in caplog.text
    assert "seika" in caplog.text or "seika" in caplog.text.lower()


async def test_discord_send_logs_debug(caplog):
    """Discord send mencatat bot pengirim dan status pengiriman."""
    coordinator, channel = await _setup_kirim_balas()
    bridge = _Bridge()
    bot = _bot("seika", "Yumenoki Seika", coordinator, bridge, 10)
    coordinator.register(bot)
    coordinator.bind_user(bot)

    msg = _Message(channel.id)
    with caplog.at_level(logging.DEBUG, "core.bot"):
        await bot.kirim_dan_balas(msg, "Halo", "Ayu", "")

    assert "SEND" in caplog.text or "status=sent" in caplog.text.lower()
