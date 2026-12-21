"""Tes Task 2: aktivitas karakter hanya dari pesan RP dan eligibility mengikuti scene."""
from __future__ import annotations

import asyncio
from typing import Any

from core.group import RPGroupCoordinator
from core.scene import SceneCoordinator


class FakeUser:
    def __init__(self, user_id: int) -> None:
        self.id = user_id


class FakeBot:
    def __init__(self, char_id: str, name: str, user_id: int) -> None:
        self.char_id = char_id
        self.card = {"name": name}
        self.user = FakeUser(user_id)
        self.initiatives: list[tuple[Any, Any, str, str, str]] = []

    async def generate_initiative(
        self, channel: Any, message: Any, user_name: str, user_persona: str, prompt: str
    ) -> None:
        self.initiatives.append((channel, message, user_name, user_persona, prompt))


class FakeChannel:
    def __init__(self, channel_id: int) -> None:
        self.id = channel_id
        self.guild = object()


class FakeMessage:
    def __init__(self, content: str, channel: Any, author_id: int = 99) -> None:
        self.content = content
        self.channel = channel
        self.author = FakeUser(author_id)
        self.id = 1


class FixedRng:
    def random(self) -> float:
        return 0.0

    def choice(self, seq: Any) -> Any:
        return seq[0] if seq else None


def _coordinator(now: list[float], **kwargs: Any) -> RPGroupCoordinator:
    return RPGroupCoordinator(
        enabled=True,
        proactive_enabled=True,
        proactive_idle_seconds=60,
        proactive_cooldown=0,
        proactive_max_per_hour=10,
        scene=SceneCoordinator(),
        clock=lambda: now[0],
        rng=FixedRng(),
        pair_every=0,
        scene_events_enabled=False,
        **kwargs,
    )


async def test_activity_only_on_rp_messages() -> None:
    now = [1000.0]
    coordinator = _coordinator(now)
    channel = FakeChannel(111)

    # Command tidak boleh dianggap pesan RP: tidak meng-update aktivitas/aktivasi.
    coordinator.note_activity(channel, FakeMessage("!scene Kafe", channel), char_id="seika")
    assert coordinator._last_activity == {}
    assert coordinator.scene.get(111).active_characters == []

    # Pesan RP biasa mencatat aktivitas dan karakter yang aktif.
    rp_message = FakeMessage("Aku masuk ke kafe.", channel)
    coordinator.note_activity(channel, rp_message, char_id="seika")
    assert coordinator._last_activity[111] == 1000.0
    assert coordinator._last_user_message[111] is rp_message
    assert coordinator.scene.get(111).active_characters == ["seika"]
    await coordinator.close()


async def test_eligibility_respects_scene() -> None:
    now = [1000.0]
    coordinator = _coordinator(now)
    channel = FakeChannel(111)
    seika = FakeBot("seika", "Seika", 10)
    yume = FakeBot("yume", "Yumenoki", 20)
    coordinator.register(seika)
    coordinator.register(yume)
    coordinator.bind_user(seika)
    coordinator.bind_user(yume)

    # Scene hanya dihuni Seika: Yumenoki tidak boleh dipilih.
    coordinator.set_scene(channel, location="Kafe", time_of_day="malam", atmosphere="hujan")
    coordinator.note_active_character(channel, "seika")
    coordinator.note_activity(channel, FakeMessage("Halo", channel))
    now[0] += 61

    assert await coordinator.maybe_proactive() is seika
    await asyncio.sleep(0)
    assert len(seika.initiatives) == 1
    assert yume.initiatives == []

    # Keluarkan Seika dari scene dan masukkan Yumenoki: pilihan harus berpindah.
    now[0] += 61
    coordinator.note_inactive_character(channel, "seika")
    coordinator.note_active_character(channel, "yume")
    assert await coordinator.maybe_proactive() is yume
    await asyncio.sleep(0)
    assert len(yume.initiatives) == 1
    assert len(seika.initiatives) == 1
    await coordinator.close()


async def test_activity_lifecycle_enter_active_inactive_exit() -> None:
    now = [1000.0]
    coordinator = _coordinator(now)
    channel = FakeChannel(222)
    seika = FakeBot("seika", "Seika", 10)
    coordinator.register(seika)
    coordinator.bind_user(seika)

    # Masuk scene lalu aktif.
    coordinator.set_scene(channel, location="Kafe")
    coordinator.note_active_character(channel, "seika")
    assert "seika" in coordinator.scene.get(222).active_characters

    # Menjadi tidak aktif, tetapi tetap berada di scene.
    coordinator.note_inactive_character(channel, "seika")
    assert coordinator.scene.get(222).active_characters == []
    assert coordinator.scene.get(222).location == "Kafe"

    # Aktif lagi, lalu keluar sepenuhnya dari scene.
    coordinator.note_active_character(channel, "seika")
    coordinator.scene.set_active(222, [])
    assert coordinator.scene.get(222).active_characters == []
    await coordinator.close()
