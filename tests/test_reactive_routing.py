"""Regression tests untuk reactive character routing dan speaker identity."""

from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace

import pytest

from core.group import RPGroupCoordinator


class FakeAuthor:
    def __init__(self, author_id, display_name, is_bot=False):
        self.id = author_id
        self.display_name = display_name
        self.bot = is_bot


class FakeMention:
    def __init__(self, author_id, is_bot=False):
        self.id = author_id
        self.bot = is_bot


class FakeReference:
    def __init__(self, resolved=None):
        self.resolved = resolved


class FakeDiscordMessage:
    def __init__(self, author, content, message_id=0, mentions=None, reference=None, channel=None):
        self.author = author
        self.content = content
        self.id = message_id
        self.mentions = mentions or []
        self.reference = reference
        self.channel = channel


class FakeChannel:
    def __init__(self, channel_id=555, is_dm=False):
        self.id = channel_id
        self.guild = None if is_dm else object()
        self._is_dm = is_dm


class FakeBot:
    def __init__(self, char_id, name, user_id):
        self.char_id = char_id
        self.card = {"name": name}
        self.user = SimpleNamespace(id=user_id)
        self.received = []
        self.initiatives = []

    async def kirim_dan_balas(self, message, prompt, user_name, user_persona, **kwargs):
        self.received.append((message, prompt, user_name, user_persona, kwargs))


def _make_msg(content, message_id=1, mentions=None, reference=None, is_dm=False, channel_id=555):
    channel = FakeChannel(channel_id=channel_id, is_dm=is_dm)
    return FakeDiscordMessage(
        author=FakeAuthor(999, "User"),
        content=content,
        message_id=message_id,
        mentions=mentions or [],
        reference=reference,
        channel=channel,
    )


def _make_coordinator():
    coordinator = RPGroupCoordinator(enabled=True, cooldown=0)
    rena = FakeBot("Rena", "Rena Oomiya", 10)
    seika = FakeBot("Seika", "Yumenoki Seika", 20)
    coordinator.register(rena)
    coordinator.register(seika)
    coordinator.bind_user(rena)
    coordinator.bind_user(seika)
    return coordinator, rena, seika


def test_resolve_primary_addressee_direct_address_rena():
    coordinator, rena, seika = _make_coordinator()
    msg = _make_msg("Rena, siapa Seika bagimu?")
    result = coordinator.resolve_primary_addressee(msg, receiving_bot=seika)
    assert result == "Rena"


def test_resolve_primary_addressee_direct_address_seika():
    coordinator, rena, seika = _make_coordinator()
    msg = _make_msg("Seika, apa pendapatmu tentang Rena?")
    result = coordinator.resolve_primary_addressee(msg, receiving_bot=rena)
    assert result == "Seika"


def test_resolve_primary_addressee_no_addressee_returns_none():
    coordinator, rena, seika = _make_coordinator()
    msg = _make_msg("Halo semua, apa kabar?")
    result = coordinator.resolve_primary_addressee(msg, receiving_bot=rena)
    assert result is None


async def test_claim_message_rejects_duplicate_id():
    coordinator, _, _ = _make_coordinator()
    assert await coordinator.claim_message(100) is True
    assert await coordinator.claim_message(100) is False


async def test_claim_message_concurrent_duplicates():
    coordinator, _, _ = _make_coordinator()
    results = await asyncio.gather(
        coordinator.claim_message(200),
        coordinator.claim_message(200),
        coordinator.claim_message(200),
    )
    assert results.count(True) == 1
    assert results.count(False) == 2


async def test_release_message_moves_to_completed():
    coordinator, _, _ = _make_coordinator()
    assert await coordinator.claim_message(300) is True
    assert 300 in coordinator._in_flight
    await coordinator.release_message(300, success=True)
    assert 300 not in coordinator._in_flight
    assert 300 in coordinator._completed


async def test_release_message_on_failure_removes_from_in_flight():
    coordinator, _, _ = _make_coordinator()
    assert await coordinator.claim_message(400) is True
    assert 400 in coordinator._in_flight
    await coordinator.release_message(400, success=False)
    assert 400 not in coordinator._in_flight
    assert 400 not in coordinator._completed


async def test_route_reactive_dispatches_to_addressee_bot():
    coordinator, rena, seika = _make_coordinator()
    msg = _make_msg("Rena, siapa Seika bagimu?")
    await coordinator.route_reactive(msg, receiving_bot=seika)
    assert len(rena.received) == 1
    assert len(seika.received) == 0
    assert rena.received[0][0] is msg


async def test_route_reactive_seika_event_first_but_rena_addressee():
    """Seika menerima event terlebih dahulu, tetapi Rena adalah addressee."""
    coordinator, rena, seika = _make_coordinator()
    msg = _make_msg("Rena, siapa kamu?")
    # Seika's on_message receives event first, delegates to coordinator
    await coordinator.route_reactive(msg, receiving_bot=seika)
    assert len(rena.received) == 1
    assert len(seika.received) == 0


async def test_route_reactive_duplicate_message_id_rejected():
    coordinator, rena, seika = _make_coordinator()
    msg_a = _make_msg("Rena, halo", message_id=1000)
    await coordinator.route_reactive(msg_a, receiving_bot=rena)
    assert len(rena.received) == 1
    assert len(seika.received) == 0
    # Sama message.id dari bot lain harus ditolak (tidak ada dispatch kedua)
    await coordinator.route_reactive(msg_a, receiving_bot=seika)
    assert len(rena.received) == 1  # still 1, no additional dispatch
    assert len(seika.received) == 0


async def test_route_reactive_topic_name_does_not_dispatch_seika():
    """Seika sebagai topik di tengah kalimat tidak membuat Seika dispatch."""
    coordinator, rena, seika = _make_coordinator()
    msg = _make_msg("Rena, apa pendapatmu tentang Seika?")
    await coordinator.route_reactive(msg, receiving_bot=rena)
    assert len(rena.received) == 1
    assert len(seika.received) == 0


async def test_route_reactive_no_addressee_returns_none():
    coordinator, rena, seika = _make_coordinator()
    msg = _make_msg("Halo semua")
    result = await coordinator.route_reactive(msg, receiving_bot=rena)
    assert result is None
    assert len(rena.received) == 0
    assert len(seika.received) == 0


async def test_route_reactive_dm_routes_to_receiving_bot():
    """DM harus diarahkan ke receiving_bot (bot yang menerima event)."""
    coordinator, rena, seika = _make_coordinator()
    msg = _make_msg("Halo", is_dm=True, channel_id=999)
    await coordinator.route_reactive(msg, receiving_bot=seika)
    assert len(seika.received) == 1
    assert len(rena.received) == 0


async def test_route_reactive_two_mentions_returns_none():
    """Dua mention karakter secara bersamaan = ambigu, tidak ada dispatch."""
    coordinator, rena, seika = _make_coordinator()
    msg = _make_msg(
        "Halo", mentions=[FakeMention(10, is_bot=True), FakeMention(20, is_bot=True)]
    )
    # Simulasi _user_to_char untuk kedua mention
    coordinator._user_to_char[10] = "Rena"
    coordinator._user_to_char[20] = "Seika"
    result = await coordinator.route_reactive(msg, receiving_bot=rena)
    assert result is None
    assert len(rena.received) == 0
    assert len(seika.received) == 0


async def test_route_reactive_nudge_off_still_dispatches():
    """Nudge OFF tidak memblokir reactive response via route_reactive."""
    from core.nudge_settings import NudgeSettings, NudgeSettingsStore

    coordinator, rena, seika = _make_coordinator()
    # Nonaktifkan nudge store
    coordinator.nudge_store = None
    msg = _make_msg("Rena, halo")
    await coordinator.route_reactive(msg, receiving_bot=seika)
    assert len(rena.received) == 1
    assert len(seika.received) == 0


async def test_activity_tracking_once_per_message_id():
    """Activity tracking hanya dicatat sekali per message ID."""
    coordinator, rena, seika = _make_coordinator()
    msg = _make_msg("Rena, halo", message_id=5000)

    await coordinator.route_reactive(msg, receiving_bot=seika)
    first_activity = coordinator._last_activity.get(555)

    await coordinator.route_reactive(msg, receiving_bot=rena)
    second_activity = coordinator._last_activity.get(555)

    # Aktivitas tidak boleh ditimpa oleh duplicate claim
    assert first_activity == second_activity
