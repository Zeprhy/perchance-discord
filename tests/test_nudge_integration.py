"""Tes integrasi Nudge: pengaturan per-channel harus benar-benar diterapkan runtime."""
from __future__ import annotations

import asyncio
from typing import Any

from commands.nudge import handle_nudge_command
from core.group import RPGroupCoordinator
from core.nudge_settings import NudgeSettings, NudgeSettingsStore
from ui.nudge_view import NudgeView


class FixedRng:
    def __init__(self, value: float) -> None:
        self.value = value

    def random(self) -> float:
        return self.value

    def choice(self, seq: Any) -> Any:
        return seq[0] if seq else None


class FakeUser:
    def __init__(self, user_id: int) -> None:
        self.id = user_id
        self.bot = False


class FakeBot:
    def __init__(self, char_id: str, name: str, user_id: int) -> None:
        self.char_id = char_id
        self.card = {"name": name}
        self.user = FakeUser(user_id)
        self.initiatives: list[tuple[Any, Any, str, str, str]] = []
        self.received: list[tuple[Any, str]] = []

    async def generate_initiative(
        self, channel: Any, message: Any, user_name: str, user_persona: str, prompt: str
    ) -> None:
        self.initiatives.append((channel, message, user_name, user_persona, prompt))

    async def kirim_dan_balas(
        self, message: Any, prompt: str, user_name: str, user_persona: str, **kwargs: Any
    ) -> None:
        self.received.append((message, prompt))


class FakeChannel:
    def __init__(self, channel_id: int) -> None:
        self.id = channel_id
        self.guild = object()


class FakeMessage:
    def __init__(
        self,
        channel: Any,
        author_id: int = 999,
        content: str = "Halo",
        message_id: int = 1,
    ) -> None:
        self.channel = channel
        self.author = FakeUser(author_id)
        self.content = content
        self.id = message_id


def _settings(**overrides: Any) -> NudgeSettings:
    base: dict[str, Any] = {
        "enabled": True,
        "talkativeness": "very_talkative",
        "scene_event_frequency": "occasional",
        "allow_character_to_character": True,
        "allow_character_to_user": True,
        "allow_solo_activity": True,
        "allow_random_scene_events": True,
        "idle_seconds": 60.0,
        "cooldown": 0.0,
        "max_per_hour": 10,
        "min_scene_event_interval": 0.0,
    }
    base.update(overrides)
    return NudgeSettings(**base)


def _make_coordinator(
    store: NudgeSettingsStore,
    *,
    now: list[float] | None = None,
    rng: Any = None,
    **kwargs: Any,
) -> RPGroupCoordinator:
    return RPGroupCoordinator(
        enabled=True,
        proactive_enabled=True,
        proactive_idle_seconds=60,
        proactive_cooldown=0,
        proactive_max_per_hour=10,
        clock=(lambda: now[0]) if now is not None else None,
        rng=rng or FixedRng(0.0),
        nudge_store=store,
        **kwargs,
    )


def _register(coordinator: RPGroupCoordinator, bot: FakeBot) -> None:
    coordinator.register(bot)
    coordinator.bind_user(bot)


async def test_nudge_off_stops_proactive() -> None:
    """Mematikan toggle utama Nudge harus menghentikan inisiatif proaktif channel."""
    store = NudgeSettingsStore(state_path=None)
    store.set(111, _settings())
    now = [1000.0]
    channel = FakeChannel(111)
    coordinator = _make_coordinator(store, now=now)
    bot = FakeBot("seika", "Seika", 10)
    _register(coordinator, bot)
    coordinator.note_activity(channel, FakeMessage(channel))

    now[0] += 61
    assert await coordinator.maybe_proactive() is bot
    await asyncio.sleep(0)
    assert len(bot.initiatives) == 1

    settings = store.get(111)
    settings.enabled = False
    store.set(111, settings)

    now[0] += 61
    assert await coordinator.maybe_proactive() is None
    assert len(bot.initiatives) == 1
    await coordinator.close()


async def test_talkativeness_adjusts_probability() -> None:
    """Talkativeness lebih tinggi harus menghasilkan peluang inisiatif lebih besar."""
    store = NudgeSettingsStore(state_path=None)
    store.set(111, _settings(talkativeness="silent"))
    now = [1000.0]
    channel = FakeChannel(111)
    coordinator = _make_coordinator(store, now=now, rng=FixedRng(0.5))
    bot = FakeBot("seika", "Seika", 10)
    _register(coordinator, bot)
    coordinator.note_activity(channel, FakeMessage(channel))

    now[0] += 61
    assert await coordinator.maybe_proactive() is None  # 0.5 > 0.05

    settings = store.get(111)
    settings.talkativeness = "very_talkative"
    store.set(111, settings)

    now[0] += 61
    assert await coordinator.maybe_proactive() is bot  # 0.5 <= 0.95
    await asyncio.sleep(0)
    assert len(bot.initiatives) == 1
    await coordinator.close()


async def test_scene_event_frequency_toggles(monkeypatch: Any) -> None:
    """Setiap tingkat scene event frequency harus mengubah peluang event runtime."""
    store = NudgeSettingsStore(state_path=None)
    store.set(111, _settings())
    now = [1000.0]
    channel = FakeChannel(111)
    coordinator = _make_coordinator(store, now=now)
    bot = FakeBot("seika", "Seika", 10)
    _register(coordinator, bot)
    coordinator.note_activity(channel, FakeMessage(channel))

    chances: list[float] = []

    def fake_event(
        channel_id: Any, rng: Any = None, chance: float = 0.0, enabled: bool = True
    ) -> None:
        chances.append(chance)

    monkeypatch.setattr(coordinator.scene, "maybe_random_event", fake_event)

    expected = {
        "rare": 0.10,
        "occasional": 0.35,
        "frequent": 0.60,
        "very_frequent": 0.85,
    }
    for frequency, chance in expected.items():
        settings = store.get(111)
        settings.scene_event_frequency = frequency
        store.set(111, settings)

        now[0] += 61
        assert await coordinator.maybe_proactive() is bot
        await asyncio.sleep(0)
        assert chances[-1] == chance

    await coordinator.close()


async def test_multi_channel_nudge_isolation() -> None:
    """Setting Nudge channel A tidak boleh memengaruhi eligibility channel B."""
    store = NudgeSettingsStore(state_path=None)
    store.set(111, _settings(enabled=False))
    store.set(222, _settings(enabled=True))
    now = [1000.0]
    channel_a = FakeChannel(111)
    channel_b = FakeChannel(222)
    coordinator = _make_coordinator(store, now=now)
    bot = FakeBot("seika", "Seika", 10)
    _register(coordinator, bot)

    coordinator.note_activity(channel_a, FakeMessage(channel_a))
    now[0] += 1
    coordinator.note_activity(channel_b, FakeMessage(channel_b))

    now[0] += 60
    assert await coordinator.maybe_proactive() is bot
    await asyncio.sleep(0)
    assert bot.initiatives[-1][0].id == 222

    settings_a = store.get(111)
    settings_a.enabled = True
    store.set(111, settings_a)
    settings_b = store.get(222)
    settings_b.enabled = False
    store.set(222, settings_b)

    now[0] += 61
    assert await coordinator.maybe_proactive() is bot
    await asyncio.sleep(0)
    assert bot.initiatives[-1][0].id == 111
    await coordinator.close()


def test_apply_nudge_settings_accepts_settings_snapshot() -> None:
    """apply_nudge_settings harus bisa menerapkan snapshot settings tanpa store."""
    coordinator = RPGroupCoordinator(enabled=True)
    coordinator.apply_nudge_settings(
        111,
        _settings(
            enabled=False,
            scene_event_frequency="rare",
            allow_character_to_character=False,
            allow_random_scene_events=False,
            idle_seconds=30.0,
            cooldown=45.0,
            max_per_hour=2,
        ),
    )
    assert coordinator.proactive_enabled is False
    assert coordinator.scene_event_chance == 0.10
    assert coordinator.pair_every is None
    assert coordinator.scene_events_enabled is False
    assert coordinator.proactive_idle_seconds == 30.0
    assert coordinator.proactive_cooldown == 45.0
    assert coordinator.proactive_max_per_hour == 2


async def test_start_proactive_respects_global_master_switch() -> None:
    """GROUP_PROACTIVE_ENABLED=false harus mencegah loop proaktif dimulai."""
    store = NudgeSettingsStore(state_path=None)
    coordinator = RPGroupCoordinator(enabled=True, nudge_store=store)
    coordinator._global_proactive_enabled = False
    _register(coordinator, FakeBot("seika", "Seika", 10))

    coordinator.start_proactive()
    assert coordinator._proactive_task is None
    await coordinator.close()


class FakeResponse:
    def __init__(self) -> None:
        self.deferred = False
        self.edited = False
        self.messages: list[Any] = []

    async def defer(self, *args: Any, **kwargs: Any) -> None:
        self.deferred = True

    async def edit_message(self, *args: Any, **kwargs: Any) -> None:
        self.edited = True

    async def send_message(self, content: Any = None, **kwargs: Any) -> None:
        self.messages.append(content)


class FakeFollowup:
    async def send(self, content: Any = None, **kwargs: Any) -> None:
        return None


class FakeInteraction:
    def __init__(self, user_id: int = 1, guild: Any = None, values: Any = None) -> None:
        self.user = FakeUser(user_id)
        self.response = FakeResponse()
        self.followup = FakeFollowup()
        self.channel = FakeChannel(111)
        self.guild = guild
        self.data = {"values": values or []}


class RecordingCoordinator:
    def __init__(self) -> None:
        self.applied: list[tuple[Any, Any, Any]] = []
        self.proactive_enabled = True
        self.started = 0

    def apply_nudge_settings(
        self,
        channel_id: Any,
        settings: Any = None,
        global_proactive_enabled: Any = None,
    ) -> None:
        self.applied.append((channel_id, settings, global_proactive_enabled))
        if settings is not None:
            self.proactive_enabled = bool(settings.enabled)

    def start_proactive(self) -> None:
        self.started += 1


async def test_gui_toggle_applies_runtime_immediately() -> None:
    """Tombol toggle GUI harus langsung menerapkan settings ke coordinator."""
    store = NudgeSettingsStore(state_path=None)
    store.set(111, _settings(enabled=True))
    coordinator = RecordingCoordinator()
    view = NudgeView(store, 111, invoker_id=1, coordinator=coordinator)

    await view._on_toggle(FakeInteraction())

    assert store.get(111).enabled is False
    assert coordinator.applied
    assert coordinator.applied[-1][0] == 111
    assert coordinator.applied[-1][1] is not None
    assert coordinator.proactive_enabled is False


async def test_gui_reset_applies_default_runtime() -> None:
    """Reset to Default harus menghapus override dan menerapkan default .env runtime."""
    store = NudgeSettingsStore(state_path=None)
    store.set(111, _settings(enabled=False))
    coordinator = RecordingCoordinator()
    coordinator.proactive_enabled = False
    view = NudgeView(store, 111, invoker_id=1, coordinator=coordinator)

    await view._on_select(FakeInteraction(values=["reset"]))

    assert store.get(111).enabled is True
    assert coordinator.proactive_enabled is True
    assert coordinator.applied
    assert coordinator.applied[-1][1] is not None


class CommandFakeGroup:
    def __init__(self, store: NudgeSettingsStore) -> None:
        self.nudge_store = store
        self._global_proactive_enabled = True


class CommandFakeBot:
    def __init__(self, store: NudgeSettingsStore) -> None:
        self.group = CommandFakeGroup(store)


class CommandFakeMessage:
    def __init__(self) -> None:
        self.channel = FakeChannel(111)
        self.author = FakeUser(1)
        self.reply_kwargs: dict[str, Any] | None = None

    async def reply(self, content: Any = None, **kwargs: Any) -> None:
        self.reply_kwargs = kwargs


async def test_nudge_command_wires_coordinator_to_view() -> None:
    """Command !nudge harus meneruskan coordinator agar Save/Reset bisa apply runtime."""
    store = NudgeSettingsStore(state_path=None)
    bot = CommandFakeBot(store)
    message = CommandFakeMessage()

    await handle_nudge_command(bot, message, "!nudge", "", "Ayu", "")

    assert message.reply_kwargs is not None
    view = message.reply_kwargs["view"]
    assert view.coordinator is bot.group
