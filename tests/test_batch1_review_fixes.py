"""Regression tests for Batch 1 code review findings (Fix 1-4)."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

import core.bot as bot_module
import core.group as group_module
from core.bot import CharacterBot
from core.group import RPGroupCoordinator
from core.scene import SceneCoordinator


class FixedRng:
    def random(self) -> float:
        return 0.0

    def choice(self, seq: Any) -> Any:
        return seq[0] if seq else None


class FakeAuthor:
    def __init__(self, author_id: int, display_name: str = "Ayu", bot: bool = False):
        self.id = author_id
        self.display_name = display_name
        self.bot = bot


class FakeChannel:
    def __init__(self, channel_id: int = 811) -> None:
        self.id = channel_id
        self.guild = object()
        self.sent: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def typing(self):
        return _Typing()

    async def send(self, *args: Any, **kwargs: Any):
        sent = _Sent(args[0] if args else kwargs.get("content"), **kwargs)
        self.sent.append((args, kwargs))
        return sent


class _Typing:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args: Any):
        return False


class _Sent:
    def __init__(self, content: Any = None, **kwargs: Any) -> None:
        self.content = content
        self.kwargs = kwargs
        self.edits: list[Any] = []

    async def edit(self, content: Any = None, **kwargs: Any):
        self.content = content
        self.edits.append((content, kwargs))

    async def delete(self):
        return None


class FakeMessage:
    def __init__(
        self,
        channel: FakeChannel,
        content: str = "Halo semua",
        *,
        author_id: int = 99,
        message_id: int = 12,
        mentions: list[Any] | None = None,
    ) -> None:
        self.channel = channel
        self.content = content
        self.author = FakeAuthor(author_id)
        self.id = message_id
        self.mentions = list(mentions or [])
        self.reference = None
        self.replies: list[_Sent] = []
        self.fail_reply = False

    async def reply(self, content: Any = None, **kwargs: Any):
        if self.fail_reply:
            raise RuntimeError("reply dispatch failed")
        sent = _Sent(content, **kwargs)
        self.replies.append(sent)
        return sent


class FakeSession:
    async def ensure_ready(self, user_name: str, user_persona: str) -> str:
        return "chat_review"


class FakeBridge:
    def __init__(self, reply: str = "Baik, aku mengerti.") -> None:
        self.reply_text = reply
        self.instructions: list[str] = []
        self.fail_generation = False

    async def kirim_pesan(self, chat_id: str, user_name: str, prompt_text: str):
        return None

    async def generate_balasan(
        self, chat_id: str, char_name: str, extra_instruction: str = ""
    ) -> str:
        self.instructions.append(extra_instruction)
        if self.fail_generation:
            raise RuntimeError("generation failed")
        return self.reply_text


def _character_bot(
    char_id: str,
    name: str,
    group: RPGroupCoordinator,
    user_id: int,
    bridge: FakeBridge | None = None,
) -> CharacterBot:
    bot = object.__new__(CharacterBot)
    bot.char_id = char_id
    bot.card = {"name": name}
    bot.bridge = bridge or FakeBridge()
    bot.session = FakeSession()
    bot.group = group
    bot.turn_lock = asyncio.Lock()
    bot._connection = SimpleNamespace(user=SimpleNamespace(id=user_id))
    bot._last_reply_messages = {}
    bot._active_views = {}
    bot.is_primary = False
    bot.cocok_trigger_nama = lambda teks: False
    return bot


def _make_coordinator(*, channel: FakeChannel, **kwargs: Any) -> RPGroupCoordinator:
    now = kwargs.pop("now", None)
    coordinator = RPGroupCoordinator(
        enabled=True,
        proactive_enabled=True,
        proactive_idle_seconds=60,
        proactive_cooldown=0,
        proactive_max_per_hour=10,
        clock=(lambda: now[0]) if now is not None else None,
        rng=FixedRng(),
        scene=SceneCoordinator(),
        scene_events_enabled=False,
        **kwargs,
    )
    return coordinator


def _setup_bots(
    monkeypatch: pytest.MonkeyPatch, count: int = 2
) -> tuple[RPGroupCoordinator, FakeChannel, list[CharacterBot]]:
    monkeypatch.setattr(bot_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    monkeypatch.setattr(bot_module, "dialogue_length_instruction", lambda: "")
    channel = FakeChannel(811)
    coordinator = _make_coordinator(channel=channel)
    coordinator.set_scene(channel, location="Kafe", time_of_day="malam")
    specs = [
        ("seika", "Seika", 10),
        ("yume", "Yumenoki", 20),
        ("rena", "Rena", 30),
    ][:count]
    bots = []
    for char_id, name, user_id in specs:
        bot = _character_bot(char_id, name, coordinator, user_id)
        coordinator.register(bot)
        coordinator.bind_user(bot)
        bots.append(bot)
    return coordinator, channel, bots


class PairBot:
    def __init__(
        self,
        char_id: str,
        name: str,
        user_id: int,
        *,
        pair_reply: str | None = "Balasan pair.",
<<<<<<< Updated upstream
=======
        coordinator: RPGroupCoordinator | None = None,
>>>>>>> Stashed changes
    ) -> None:
        self.char_id = char_id
        self.card = {"name": name}
        self.user = SimpleNamespace(id=user_id)
        self.pair_reply_text = pair_reply
        self.initiatives: list[dict[str, Any]] = []
        self.pair_responses: list[dict[str, Any]] = []
        self._last_reply_messages: dict[int, Any] = {}
<<<<<<< Updated upstream
=======
        self.coordinator = coordinator
>>>>>>> Stashed changes

    async def generate_initiative(
        self,
        channel: Any,
        message: Any,
        user_name: str,
        user_persona: str,
        prompt: str,
        *,
        recipient_char: Any = None,
    ):
        self.initiatives.append(
            {
                "channel": channel,
                "message": message,
                "user_name": user_name,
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
        channel: Any,
        message: Any,
        source_bot: Any,
        source_text: str,
        user_name: str,
        user_persona: str,
        *,
        prompt: str = "",
        scene_context: str = "",
        shared_history: Any = None,
        group_depth: int = 1,
        group_visited: Any = None,
<<<<<<< Updated upstream
=======
        fallback_message: Any = None,
>>>>>>> Stashed changes
    ):
        self.pair_responses.append(
            {
                "channel": channel,
                "message": message,
                "source_bot": source_bot,
                "source_text": source_text,
                "prompt": prompt,
                "scene_context": scene_context,
                "shared_history": shared_history,
                "group_depth": group_depth,
                "group_visited": group_visited,
            }
        )
<<<<<<< Updated upstream
=======
        # Mirror production CharacterBot.generate_pair_reply: mencatat
        # dialog target ke riwayat bersama setelah balasan berhasil disusun.
        if self.pair_reply_text is not None and self.coordinator is not None:
            self.coordinator.record_shared_dialogue(
                channel,
                self.card.get("name", self.char_id),
                self.pair_reply_text,
                self.char_id,
            )
>>>>>>> Stashed changes
        return self.pair_reply_text


async def _drain(coordinator: RPGroupCoordinator) -> None:
    for _ in range(50):
        await asyncio.sleep(0)
        tasks = [task for task in list(coordinator._tasks) if not task.done()]
        if not tasks:
            return
        await asyncio.gather(*tasks, return_exceptions=True)


def _pair_setup(
    monkeypatch: pytest.MonkeyPatch,
    *,
    names: tuple[tuple[str, str, int], ...] = (
        ("a", "Ayu", 10),
        ("b", "Bima", 20),
        ("c", "Citra", 30),
    ),
    pair_every: int = 1,
):
    monkeypatch.setattr(group_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    now = [1000.0]
    channel = FakeChannel(900)
    coordinator = _make_coordinator(
        channel=channel,
        now=now,
        pair_every=pair_every,
    )
    coordinator.set_scene(channel, location="Kafe", time_of_day="malam")
    coordinator.push_scene_event(channel, "Lampu berkedip")
<<<<<<< Updated upstream
    bots = [PairBot(char_id, name, user_id) for char_id, name, user_id in names]
=======
    bots = [PairBot(char_id, name, user_id, coordinator=coordinator) for char_id, name, user_id in names]
>>>>>>> Stashed changes
    for bot in bots:
        coordinator.register(bot)
        coordinator.bind_user(bot)
    message = FakeMessage(channel, "Halo semua")
    coordinator.note_activity(channel, message)
    now[0] += 61
    return coordinator, channel, message, bots


# ---------------------------------------------------------------------------
# Fix 1 - participation only after successful involvement
# ---------------------------------------------------------------------------


async def test_only_responding_bot_becomes_active_on_shared_message(monkeypatch):
    coordinator, channel, [seika, yume] = _setup_bots(monkeypatch, count=2)
    message = FakeMessage(channel, f"<@{seika.user.id}> Halo Seika", mentions=[seika.user])

    # Bot yang tidak dituju menerima event yang sama tetapi tidak berpartisipasi.
    await yume.on_message(message)
    assert coordinator.scene.get(channel.id).active_characters == []
    assert yume.bridge.instructions == []

    await seika.on_message(message)
    assert coordinator.scene.get(channel.id).active_characters == ["seika"]
    assert len(seika.bridge.instructions) == 1
    assert len(message.replies) == 1
    await coordinator.close()


async def test_command_and_ignored_message_do_not_activate_character(monkeypatch):
    coordinator, channel, [seika] = _setup_bots(monkeypatch, count=1)

    async def fake_command(**kwargs: Any) -> bool:
        return True

    monkeypatch.setattr(bot_module, "handle_feature_command", fake_command)
    await seika.on_message(FakeMessage(channel, "!scene Kafe"))
    assert coordinator.scene.get(channel.id).active_characters == []

    # Pesan RP yang tidak menyapa/menyebut karakter ini diabaikan oleh bot.
    await seika.on_message(FakeMessage(channel, "Halo semua"))
    assert coordinator.scene.get(channel.id).active_characters == []
    assert seika.bridge.instructions == []
    await coordinator.close()


async def test_failed_generation_or_dispatch_does_not_activate_character(monkeypatch):
    coordinator, channel, [seika] = _setup_bots(monkeypatch, count=1)
    seika_message = FakeMessage(
        channel, f"<@{seika.user.id}> Halo", mentions=[seika.user]
    )
    seika.bridge.fail_generation = True

    await seika.on_message(seika_message)
    assert coordinator.scene.get(channel.id).active_characters == []
    assert coordinator.shared_dialogue_history(channel) == ()

    # Generation sukses tetapi dispatch ke Discord gagal.
    seika.bridge.fail_generation = False

    async def broken_send(*args: Any, **kwargs: Any):
        raise RuntimeError("dispatch failed")

    monkeypatch.setattr(bot_module, "send_formatted_reply", broken_send)
    await seika.on_message(
        FakeMessage(channel, f"<@{seika.user.id}> Halo lagi", mentions=[seika.user])
    )
    assert coordinator.scene.get(channel.id).active_characters == []
    assert coordinator.shared_dialogue_history(channel) == ()
    await coordinator.close()


async def test_activity_is_idempotent_and_preserves_other_active_characters_and_scene(
    monkeypatch,
):
    coordinator, channel, [seika, yume] = _setup_bots(monkeypatch, count=2)
    coordinator.note_active_character(channel, "rena")
    coordinator.note_active_character(channel, "rena")
    assert coordinator.scene.get(channel.id).active_characters == ["rena"]

    message = FakeMessage(
        channel, f"<@{seika.user.id}> Halo", mentions=[seika.user]
    )
    await seika.on_message(message)
    await seika.on_message(message)

    scene = coordinator.scene.get(channel.id)
    assert scene.active_characters == ["rena", "seika"]
    assert "yume" not in scene.active_characters
    assert scene.location == "Kafe"
    assert scene.time_of_day == "malam"
    await coordinator.close()


async def test_pair_pipeline_registers_both_participants_and_preserves_scene(monkeypatch):
    coordinator, channel, _message, [a, b] = _pair_setup(
        monkeypatch, names=(("a", "Ayu", 10), ("b", "Bima", 20))
    )

    assert await coordinator.maybe_proactive() is a
    await _drain(coordinator)

    assert len(a.initiatives) == 1
    assert len(b.pair_responses) == 1
    scene = coordinator.scene.get(channel.id)
    assert scene.active_characters == ["a", "b"]
    assert scene.location == "Kafe"
    assert scene.events and scene.events[0].description == "Lampu berkedip"
    await coordinator.close()


async def test_pair_pipeline_does_not_activate_target_that_never_replied(monkeypatch):
    coordinator, channel, _message, [a, b] = _pair_setup(
        monkeypatch, names=(("a", "Ayu", 10), ("b", "Bima", 20))
    )
    b.pair_reply_text = None

    assert await coordinator.maybe_proactive() is a
    await _drain(coordinator)

    assert len(a.initiatives) == 1
    assert len(b.pair_responses) == 1
    assert coordinator.scene.get(channel.id).active_characters == ["a"]
    await coordinator.close()


# ---------------------------------------------------------------------------
# Fix 2 - pair reply Discord message reference
# ---------------------------------------------------------------------------


async def test_pair_reply_uses_source_character_message_as_reply_reference(monkeypatch):
    coordinator, channel, user_message, [a, b] = _pair_setup(
        monkeypatch, names=(("a", "Ayu", 10), ("b", "Bima", 20))
    )
    source_message = SimpleNamespace(id=555, content="Halo Bima, apa kabar?")
    a._last_reply_messages[channel.id] = source_message

    assert await coordinator.maybe_proactive() is a
    await _drain(coordinator)

    response = b.pair_responses[0]
    assert response["message"] is source_message
    assert response["message"] is not user_message
    assert response["source_bot"] is a
    assert "Halo Bima" in response["source_text"]
    history = coordinator.shared_dialogue_history(channel)
    assert [entry["speaker"] for entry in history] == ["Ayu", "Bima"]
    await coordinator.close()


async def test_pair_reply_falls_back_to_user_message_when_source_message_missing(
    monkeypatch,
):
    coordinator, _channel, user_message, [a, b] = _pair_setup(
        monkeypatch, names=(("a", "Ayu", 10), ("b", "Bima", 20))
    )
    assert a._last_reply_messages == {}

    assert await coordinator.maybe_proactive() is a
    await _drain(coordinator)

    assert b.pair_responses[0]["message"] is user_message
    await coordinator.close()


async def test_pair_reply_uses_safe_fallback_when_source_message_is_invalid(monkeypatch):
    monkeypatch.setattr(bot_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    monkeypatch.setattr(bot_module, "dialogue_length_instruction", lambda: "")
    channel = FakeChannel(901)
    coordinator = _make_coordinator(channel=channel)
    coordinator.set_scene(channel, location="Kafe")
    coordinator.record_shared_dialogue(channel, "Seika", "Halo Bima", "seika")
    yume = _character_bot("yume", "Yumenoki", coordinator, 20)
    coordinator.register(yume)
    coordinator.bind_user(yume)
    source = SimpleNamespace(char_id="seika", card={"name": "Seika"})
    invalid_source_message = FakeMessage(channel)
    invalid_source_message.fail_reply = True
    fallback_message = FakeMessage(channel)

    reply = await yume.generate_pair_reply(
        channel=channel,
        message=invalid_source_message,
        source_bot=source,
        source_text="Halo Bima",
        user_name="Ayu",
        user_persona="",
        prompt='[REAKSI KARAKTER LAIN: Seika berkata "Halo Bima".]',
        scene_context=coordinator.scene_context(channel),
        shared_history=coordinator.shared_dialogue_history(channel),
        fallback_message=fallback_message,
    )

    assert reply == "Baik, aku mengerti."
    assert invalid_source_message.replies == []
    assert len(fallback_message.replies) == 1
    instruction = yume.bridge.instructions[-1]
    assert "[SPEAKER: Yumenoki]" in instruction
    assert "[RECIPIENT: Seika]" in instruction
    history = coordinator.shared_dialogue_history(channel)
    assert history[-1]["speaker"] == "Yumenoki"
    assert "Baik, aku mengerti." in history[-1]["text"]
    assert coordinator.scene.get(channel.id).active_characters == ["yume"]
    await coordinator.close()


async def test_pair_reply_uses_channel_send_fallback_without_fallback_message(monkeypatch):
    monkeypatch.setattr(bot_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    monkeypatch.setattr(bot_module, "dialogue_length_instruction", lambda: "")
    channel = FakeChannel(902)
    coordinator = _make_coordinator(channel=channel)
    yume = _character_bot("yume", "Yumenoki", coordinator, 20)
    coordinator.register(yume)
    coordinator.bind_user(yume)
    invalid_source_message = FakeMessage(channel)
    invalid_source_message.fail_reply = True
    source = SimpleNamespace(char_id="seika", card={"name": "Seika"})

    reply = await yume.generate_pair_reply(
        channel=channel,
        message=invalid_source_message,
        source_bot=source,
        source_text="Halo Bima",
        user_name="Ayu",
        user_persona="",
    )

    assert reply == "Baik, aku mengerti."
    assert invalid_source_message.replies == []
    assert len(channel.sent) == 1
    await coordinator.close()


# ---------------------------------------------------------------------------
# Fix 3 - pair repetition/exclusion guard
# ---------------------------------------------------------------------------


def _pairs_from_bots(bots: list[PairBot]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for target in bots:
        for response in target.pair_responses:
            pairs.append((response["source_bot"].char_id, target.char_id))
    return pairs


async def test_pair_exclusion_skips_immediate_repeat_after_task_completed_and_allows_other_pair(
    monkeypatch,
):
    coordinator, channel, _message, [a, b, c] = _pair_setup(monkeypatch)
    for bot in (a, b, c):
        coordinator.note_active_character(channel, bot.char_id)
    key = str(channel.id)

    assert await coordinator.maybe_proactive() is a
    await _drain(coordinator)
    assert [task for task in coordinator._tasks if not task.done()] == []
    assert coordinator._proactive_rounds[key] == 1
    assert _pairs_from_bots([a, b, c]) == [("a", "b")]

    # Task pertama sudah selesai; guard tetap mencegah pasangan yang sama
    # dipilih langsung pada kesempatan berikutnya.
    assert await coordinator.maybe_proactive() is a
    await _drain(coordinator)
    assert [task for task in coordinator._tasks if not task.done()] == []
    assert coordinator._proactive_rounds[key] == 2
<<<<<<< Updated upstream
    assert _pairs_from_bots([a, b, c])[-1] != ("a", "b")
    assert _pairs_from_bots([a, b, c])[-1] == ("a", "c")
=======
    # Ronde kedua harus menjadi pasangan lain (a-c), bukan a-b langsung lagi.
    assert (c.pair_responses[-1]["source_bot"].char_id, c.char_id) == ("a", "c")
    assert len(b.pair_responses) == 1  # Bima tidak dipakai pada ronde kedua
>>>>>>> Stashed changes
    await coordinator.close()


async def test_pair_guard_releases_after_exclusion_window_but_not_locked_forever(
    monkeypatch,
):
    coordinator, channel, _message, [a, b, c] = _pair_setup(monkeypatch)
    for bot in (a, b, c):
        coordinator.note_active_character(channel, bot.char_id)
    key = str(channel.id)

    assert await coordinator.maybe_proactive() is a
    await _drain(coordinator)
    assert _pairs_from_bots([a, b, c]) == [("a", "b")]

    assert await coordinator.maybe_proactive() is a
    await _drain(coordinator)
<<<<<<< Updated upstream
    assert _pairs_from_bots([a, b, c])[-1] == ("a", "c")
=======
    assert (c.pair_responses[-1]["source_bot"].char_id, c.char_id) == ("a", "c")
    assert len(b.pair_responses) == 1
    assert len(c.pair_responses) == 1
>>>>>>> Stashed changes

    # Ronde ketiga: exclusion window satu ronde sudah lewat, A-B boleh lagi.
    assert await coordinator.maybe_proactive() is a
    await _drain(coordinator)
    assert coordinator._proactive_rounds[key] == 3
<<<<<<< Updated upstream
    assert _pairs_from_bots([a, b, c])[-1] == ("a", "b")
    # Guard tidak mengunci pasangan lain atau karakter aktif selamanya.
    assert len(a.initiatives) == 3
    assert len(c.pair_responses) == 1
    assert len(b.pair_responses) == 2
=======
    # Bima dipakai lagi pada ronde ketiga (window satu ronde sudah lewat).
    assert len(b.pair_responses) == 2
    assert (b.pair_responses[-1]["source_bot"].char_id, b.char_id) == ("a", "b")
    # Guard tidak mengunci pasangan lain atau karakter aktif selamanya.
    assert len(a.initiatives) == 3
    assert len(c.pair_responses) == 1
>>>>>>> Stashed changes
    await coordinator.close()


# ---------------------------------------------------------------------------
# Fix 4 - immutable shared dialogue snapshot
# ---------------------------------------------------------------------------


async def test_shared_dialogue_snapshot_is_immutable_and_formatter_still_works(
    monkeypatch,
):
    coordinator, channel, [seika] = _setup_bots(monkeypatch, count=1)
    returned = coordinator.record_shared_dialogue(
        channel, "Seika", "Halo semua", "seika"
    )
    assert returned is not None
    with pytest.raises((TypeError, AttributeError)):
        returned["text"] = "diubah dari luar"  # type: ignore[index]

    history = coordinator.shared_dialogue_history(channel)
    assert isinstance(history, tuple)
    assert len(history) == 1
    entry = history[0]
    assert not isinstance(entry, dict)
    assert entry["speaker"] == "Seika"
    assert entry["text"] == "Halo semua"
    assert entry["char_id"] == "seika"
    assert entry.get("speaker") == "Seika"
    assert entry.text == "Halo semua"
    assert dict(entry) == {
        "speaker": "Seika",
        "text": "Halo semua",
        "char_id": "seika",
    }

    with pytest.raises((TypeError, AttributeError)):
        entry["text"] = "ubah"  # type: ignore[index]
    with pytest.raises((TypeError, AttributeError)):
        entry.text = "ubah"  # type: ignore[attr-defined]
    with pytest.raises((TypeError, AttributeError)):
        entry.update({"text": "ubah"})  # type: ignore[attr-defined]

    second = coordinator.shared_dialogue_history(channel)
    assert second == history
    assert second[0]["text"] == "Halo semua"
    assert (
        coordinator.format_shared_dialogue_history(channel)
        == "[RIWAYAT DIALOG BERSAMA]\n- Seika: Halo semua"
    )

    # Reactive/proactive/pair consumers can normalize the frozen entries.
    bot = _character_bot("yume", "Yumenoki", coordinator, 20)
    ctx = bot._build_interaction_context(bot, "Ayu", "", history, "")
    assert ctx.shared_history == (("Seika", "Halo semua"),)
    assert "- Seika: Halo semua" in ctx.prompt_block()
    assert "Halo semua" in bot._shared_dialogue_block(channel)
    await coordinator.close()
