"""Tes Task 5: dedicated character-to-character conversation pipeline."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from core.group import RPGroupCoordinator
from core.scene import SceneCoordinator


class FixedRng:
    def random(self) -> float:
        return 0.0

    def choice(self, seq):
        return seq[0] if seq else None


class FakeUser:
    def __init__(self, user_id: int) -> None:
        self.id = user_id


class FakeChannel:
    def __init__(self, channel_id: int = 811) -> None:
        self.id = channel_id
        self.guild = object()


class FakeMessage:
    def __init__(self, channel: FakeChannel) -> None:
        self.channel = channel
        self.author = FakeUser(99)
        self.content = "Halo semua"
        self.id = 12


class PairBot:
    def __init__(self, char_id: str, name: str, user_id: int) -> None:
        self.char_id = char_id
        self.card = {"name": name}
        self.user = FakeUser(user_id)
        self.initiatives: list[dict] = []
        self.pair_responses: list[dict] = []
        self.kirim_calls: list[tuple] = []

    async def generate_initiative(
        self,
        channel,
        message,
        user_name,
        user_persona,
        prompt,
        *,
        recipient_char=None,
    ):
        self.initiatives.append(
            {
                "channel": channel,
                "message": message,
                "user_name": user_name,
                "user_persona": user_persona,
                "prompt": prompt,
                "recipient_char": recipient_char,
            }
        )
        recipient_name = getattr(recipient_char, "card", {}).get("name", "")
        if recipient_name:
            return f"Halo {recipient_name}, apa kabar?"
        return "Ada yang menarik di sini."

    async def generate_pair_reply(
        self,
        channel,
        message,
        source_bot,
        source_text,
        user_name,
        user_persona,
        *,
        prompt="",
        scene_context="",
        shared_history=None,
        group_depth=1,
        group_visited=None,
    ):
        self.pair_responses.append(
            {
                "channel": channel,
                "message": message,
                "source_bot": source_bot,
                "source_text": source_text,
                "user_name": user_name,
                "user_persona": user_persona,
                "prompt": prompt,
                "scene_context": scene_context,
                "shared_history": shared_history,
                "group_depth": group_depth,
                "group_visited": group_visited,
            }
        )
        return f"Baik {source_bot.card['name']}."

    async def kirim_dan_balas(self, *args, **kwargs):
        self.kirim_calls.append((args, kwargs))
        raise AssertionError(
            "Pipeline pasangan tidak boleh memakai kirim_dan_balas sebagai target"
        )


def _setup(*, bots: int = 2):
    now = [1000.0]
    coordinator = RPGroupCoordinator(
        enabled=True,
        proactive_enabled=True,
        proactive_idle_seconds=60,
        proactive_cooldown=0,
        proactive_max_per_hour=10,
        clock=lambda: now[0],
        rng=FixedRng(),
        pair_every=1,
        scene=SceneCoordinator(),
        scene_events_enabled=False,
    )
    channel = FakeChannel()
    message = FakeMessage(channel)
    coordinator.set_scene(channel, location="Kafe", time_of_day="malam")
    seika = PairBot("seika", "Seika", 10)
    yume = PairBot("yume", "Yumenoki", 20)
    coordinator.register(seika)
    coordinator.bind_user(seika)
    if bots >= 2:
        coordinator.register(yume)
        coordinator.bind_user(yume)
        coordinator.note_active_character(channel, "seika")
        coordinator.note_active_character(channel, "yume")
    else:
        coordinator.note_active_character(channel, "seika")
    coordinator.note_activity(channel, message)
    now[0] += 61
    return coordinator, now, channel, message, seika, yume


async def _drain(coordinator: RPGroupCoordinator) -> None:
    for _ in range(50):
        await asyncio.sleep(0)
        tasks = [task for task in list(coordinator._tasks) if not task.done()]
        if not tasks:
            return
        await asyncio.gather(*tasks, return_exceptions=True)


async def test_pair_conversation_deterministic() -> None:
    coordinator, _now, channel, _message, seika, yume = _setup(bots=2)

    first = await coordinator.maybe_proactive()
    assert first is seika
    await _drain(coordinator)

    # Tepat satu percakapan pasangan: satu pembuka + satu tanggapan target.
    assert len(seika.initiatives) == 1
    assert len(yume.pair_responses) == 1
    assert seika.initiatives[0]["recipient_char"] is yume
    assert "Yumenoki" in seika.initiatives[0]["prompt"]
    assert "PERCAKAPAN KARAKTER" in seika.initiatives[0]["prompt"]
    response = yume.pair_responses[0]
    assert response["source_bot"] is seika
    assert "Halo Yumenoki, apa kabar?" in response["source_text"]
    assert "Kafe" in response["scene_context"]
    assert response["channel"] is channel
    assert seika.kirim_calls == []
    assert yume.kirim_calls == []
    assert coordinator._pair_visited[channel.id]
    await coordinator.close()


async def test_no_self_reply() -> None:
    # Satu bot: tidak boleh ada pasangan yang membalas dirinya sendiri.
    coordinator, _now, _channel, _message, seika, yume = _setup(bots=1)
    assert await coordinator.maybe_proactive() is seika
    await _drain(coordinator)
    assert len(seika.initiatives) == 1
    assert seika.pair_responses == []
    assert seika.kirim_calls == []
    assert yume.pair_responses == []
    await coordinator.close()

    # Dua bot: sumber dan target selalu karakter berbeda.
    coordinator2, _now2, _channel2, _message2, seika2, yume2 = _setup(bots=2)
    assert await coordinator2.maybe_proactive() is seika2
    await _drain(coordinator2)
    assert len(seika2.initiatives) == 1
    assert len(yume2.pair_responses) == 1
    assert yume2.pair_responses[0]["source_bot"] is not yume2
    assert yume2.pair_responses[0]["source_bot"].char_id != yume2.char_id
    assert seika2.pair_responses == []
    await coordinator2.close()


async def test_group_visited_prevents_immediate_repeat() -> None:
    coordinator, _now, channel, _message, seika, yume = _setup(bots=2)

    assert await coordinator.maybe_proactive() is seika
    key = str(channel.id)
    assert coordinator._proactive_rounds[key] == 1

    # Selagi percakapan pasangan ronde ini berjalan, panggilan langsung
    # berikutnya tidak boleh membuat pasangan yang sama bicara lagi.
    assert await coordinator.maybe_proactive() is None
    assert coordinator._proactive_rounds[key] == 1
    await _drain(coordinator)
    assert len(seika.initiatives) == 1
    assert len(yume.pair_responses) == 1

    visited = yume.pair_responses[0]["group_visited"]
    assert visited is not None
    assert "seika" in visited
    assert "yume" not in visited

    # Setelah counter ronde bergerak maju, pasangan boleh bicara lagi.
    assert await coordinator.maybe_proactive() is seika
    await _drain(coordinator)
    assert coordinator._proactive_rounds[key] == 2
    assert len(seika.initiatives) == 2
    assert len(yume.pair_responses) == 2
    assert seika.kirim_calls == []
    assert yume.kirim_calls == []
    await coordinator.close()


async def test_pair_does_not_use_kirim_dan_balas_as_target() -> None:
    coordinator, _now, _channel, _message, seika, yume = _setup(bots=2)

    assert await coordinator.maybe_proactive() is seika
    await _drain(coordinator)

    assert seika.kirim_calls == []
    assert yume.kirim_calls == []
    assert len(yume.pair_responses) == 1
    assert len(yume.initiatives) == 0

    response = yume.pair_responses[0]
    assert response["group_depth"] == 1
    assert "REAKSI KARAKTER LAIN" in response["prompt"]
    assert "Seika" in response["prompt"]
    history = response["shared_history"]
    assert history and history[-1]["speaker"] == "Seika"
    assert "Halo Yumenoki" in history[-1]["text"]
    await coordinator.close()
