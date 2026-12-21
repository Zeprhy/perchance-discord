import asyncio
from types import SimpleNamespace

import core.group as group_module
from core.group import RPGroupCoordinator
from core.nudge_settings import NudgeSettings, NudgeSettingsStore
from core.scene import SceneCoordinator


class FakeAuthor:
    def __init__(self, author_id, display_name):
        self.id = author_id
        self.display_name = display_name


class FakeDiscordMessage:
    def __init__(self, author, content, message_id=0):
        self.author = author
        self.content = content
        self.id = message_id


class FakeChannel:
    def __init__(self, messages):
        self.id = 555
        self._messages = list(messages)

    def history(self, limit=20):
        messages = list(reversed(self._messages))[:limit]
        return FakeAsyncIterator(messages)


class FakeAsyncIterator:
    def __init__(self, items):
        self._items = list(items)
        self._index = 0

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self._index >= len(self._items):
            raise StopAsyncIteration
        item = self._items[self._index]
        self._index += 1
        return item


class FakeBot:
    def __init__(self, char_id, name, user_id):
        self.char_id = char_id
        self.card = {"name": name}
        self.user = SimpleNamespace(id=user_id)
        self.received = []
        self.initiatives = []

    async def kirim_dan_balas(self, message, prompt, user_name, user_persona, **kwargs):
        self.received.append((message, prompt, user_name, user_persona, kwargs))

    async def generate_initiative(self, channel, message, user_name, user_persona, prompt):
        self.initiatives.append((channel, message, user_name, user_persona, prompt))


async def test_collect_context_membaca_pesan_sejak_giliran_terakhir(monkeypatch):
    monkeypatch.setattr(group_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    coordinator = RPGroupCoordinator(enabled=True, cooldown=0)
    seika = FakeBot("seika", "Seika", 10)
    yume = FakeBot("yume", "Yumenoki", 20)
    coordinator.register(seika)
    coordinator.register(yume)
    coordinator.bind_user(seika)
    coordinator.bind_user(yume)

    channel = FakeChannel(
        [
            FakeDiscordMessage(FakeAuthor(99, "Ayu"), "Pesan lama", 1),
            FakeDiscordMessage(FakeAuthor(10, "Seika"), "Balasanku dulu", 2),
            FakeDiscordMessage(FakeAuthor(99, "Ayu"), "Apa kabar?", 3),
            FakeDiscordMessage(FakeAuthor(20, "Yumenoki"), "Halo <@10>", 4),
        ]
    )

    context = await coordinator.collect_context(seika, channel)

    assert "Seika: Balasanku dulu" not in context
    assert "Ayu: Apa kabar?" in context
    assert "Yumenoki: Halo @Seika" in context
    assert "KONTEKS ADEGAN GRUP" in context

    excluded = await coordinator.collect_context(seika, channel, exclude_message_id=3)
    assert "Apa kabar" not in excluded
    assert "Yumenoki: Halo @Seika" in excluded


async def test_maybe_schedule_reactions_memilih_karakter_yang_disebut(monkeypatch):
    monkeypatch.setattr(group_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    coordinator = RPGroupCoordinator(enabled=True, cooldown=0, max_depth=2)
    seika = FakeBot("seika", "Seika", 10)
    yume = FakeBot("yume", "Yumenoki", 20)
    coordinator.register(seika)
    coordinator.register(yume)
    coordinator.bind_user(seika)
    coordinator.bind_user(yume)

    source_message = SimpleNamespace(id=100)
    channel = FakeChannel([])
    scheduled = coordinator.maybe_schedule_reactions(
        seika,
        channel,
        source_message,
        "*Seika menoleh ke Yumenoki.*",
    )

    assert scheduled == [yume]
    await asyncio.sleep(0)
    assert len(yume.received) == 1
    _, prompt, user_name, _, kwargs = yume.received[0]
    assert "REAKSI KARAKTER LAIN" in prompt
    assert "Seika" in prompt
    assert user_name == "Ayu"
    assert kwargs["group_depth"] == 1
    assert kwargs["notify_group"] is True
    await coordinator.close()


async def test_maybe_schedule_reactions_menghormati_cooldown_dan_depth(monkeypatch):
    monkeypatch.setattr(group_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    coordinator = RPGroupCoordinator(enabled=True, cooldown=100, max_depth=1)
    seika = FakeBot("seika", "Seika", 10)
    yume = FakeBot("yume", "Yumenoki", 20)
    coordinator.register(seika)
    coordinator.register(yume)
    coordinator.bind_user(seika)
    coordinator.bind_user(yume)
    channel = FakeChannel([])
    source_message = SimpleNamespace(id=100)

    first = coordinator.maybe_schedule_reactions(
        seika, channel, source_message, "Halo Yumenoki"
    )
    second = coordinator.maybe_schedule_reactions(
        seika, channel, source_message, "Halo lagi Yumenoki"
    )
    too_deep = coordinator.maybe_schedule_reactions(
        seika, channel, source_message, "Halo Yumenoki", depth=1
    )

    assert first == [yume]
    assert second == []
    assert too_deep == []
    await coordinator.close()


async def test_maybe_schedule_reactions_mention_discord_dan_skip_visited():
    coordinator = RPGroupCoordinator(enabled=True, cooldown=0, max_depth=2)
    seika = FakeBot("seika", "Seika", 10)
    yume = FakeBot("yume", "Yumenoki", 20)
    coordinator.register(seika)
    coordinator.register(yume)
    coordinator.bind_user(seika)
    coordinator.bind_user(yume)
    channel = FakeChannel([])
    source_message = SimpleNamespace(id=100)

    scheduled = coordinator.maybe_schedule_reactions(
        seika, channel, source_message, "Hai <@20>"
    )
    assert scheduled == [yume]

    scheduled_visited = coordinator.maybe_schedule_reactions(
        seika,
        channel,
        source_message,
        "Hai <@20>",
        visited=frozenset({"yume"}),
    )
    assert scheduled_visited == []
    await coordinator.close()


async def test_maybe_schedule_reactions_tidak_mengirim_ke_pengirim_sendiri(
    monkeypatch,
):
    """Karangan sumber tidak pernah dijadikan target balasannya sendiri,
    meski nama sumber disebut dalam teks."""
    monkeypatch.setattr(group_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    coordinator = RPGroupCoordinator(enabled=True, cooldown=0, max_depth=2)
    seika = FakeBot("seika", "Seika", 10)
    yume = FakeBot("yume", "Yumenoki", 20)
    coordinator.register(seika)
    coordinator.register(yume)
    coordinator.bind_user(seika)
    coordinator.bind_user(yume)
    channel = FakeChannel([])
    source_message = SimpleNamespace(id=100)

    scheduled = coordinator.maybe_schedule_reactions(
        seika, channel, source_message, "Hai Seika, kabar Yumenoki?"
    )
    char_ids = [t.char_id for t in scheduled]
    assert "seika" not in char_ids, f"sumber tidak boleh jadi target sendiri: {char_ids}"
    assert char_ids == ["yume"], f"expected only Yumenoki, got {char_ids}"
    await asyncio.sleep(0)
    assert len(seika.received) == 0  # sumber tidak membalas diri sendiri
    assert len(yume.received) == 1
    await coordinator.close()


async def test_maybe_schedule_reactions_visited_mencegah_rantai_balik(
    monkeypatch,
):
    """Karakter yang sudah ada dalam visited tidak ditargetkan ulang,
    mencegah rantai balasan A <-> B tak berujung."""
    monkeypatch.setattr(group_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    coordinator = RPGroupCoordinator(enabled=True, cooldown=0, max_depth=2)
    seika = FakeBot("seika", "Seika", 10)
    yume = FakeBot("yume", "Yumenoki", 20)
    coordinator.register(seika)
    coordinator.register(yume)
    coordinator.bind_user(seika)
    coordinator.bind_user(yume)
    channel = FakeChannel([])
    source_message = SimpleNamespace(id=100)

    # A (seika) membalas menyebut B (yume).
    scheduled = coordinator.maybe_schedule_reactions(
        seika, channel, source_message, "Hai Yumenoki"
    )
    assert [t.char_id for t in scheduled] == ["yume"]
    await asyncio.sleep(0)
    assert len(yume.received) == 1

    # B (yume) membalas menyebut A (seika), tetapi A sudah dalam visited.
    scheduled_kembali = coordinator.maybe_schedule_reactions(
        yume,
        channel,
        source_message,
        "Hai Seika",
        visited=frozenset({"seika", "yume"}),
    )
    assert scheduled_kembali == []
    await asyncio.sleep(0)
    assert len(seika.received) == 0  # A tidak ditargetkan ulang
    await coordinator.close()


async def test_maybe_schedule_reactions_target_di_cooldown_dilewati(monkeypatch):
    """Target yang baru saja merespons tidak dijadwalkan ulang dalam cooldown."""
    monkeypatch.setattr(group_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    coordinator = RPGroupCoordinator(enabled=True, cooldown=100, max_depth=2)
    seika = FakeBot("seika", "Seika", 10)
    yume = FakeBot("yume", "Yumenoki", 20)
    coordinator.register(seika)
    coordinator.register(yume)
    coordinator.bind_user(seika)
    coordinator.bind_user(yume)
    channel = FakeChannel([])
    source_message = SimpleNamespace(id=100)

    first = coordinator.maybe_schedule_reactions(
        seika, channel, source_message, "Hai Yumenoki"
    )
    assert [t.char_id for t in first] == ["yume"]
    # Sekali lagi segera (masih dalam cooldown 100 detik) -> dilewati.
    second = coordinator.maybe_schedule_reactions(
        seika, channel, source_message, "Hai lagi Yumenoki"
    )
    assert second == []
    await coordinator.close()


def _proactive_setup(monkeypatch, **kwargs):
    monkeypatch.setattr(group_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    now = [1000.0]
    coordinator = RPGroupCoordinator(
        enabled=True,
        proactive_enabled=True,
        proactive_idle_seconds=60,
        proactive_cooldown=300,
        proactive_max_per_hour=2,
        clock=lambda: now[0],
        **kwargs,
    )
    seika = FakeBot("seika", "Seika", 10)
    yume = FakeBot("yume", "Yumenoki", 20)
    coordinator.register(seika)
    coordinator.register(yume)
    coordinator.bind_user(seika)
    coordinator.bind_user(yume)
    channel = FakeChannel([])
    channel.guild = object()
    message = FakeDiscordMessage(FakeAuthor(99, "Ayu"), "Halo", 1)
    message.channel = channel
    coordinator.note_activity(channel, message)
    return coordinator, now, seika, yume, channel, message


async def test_proactive_memulai_topik_setelah_idle_dan_cooldown(monkeypatch):
    coordinator, now, seika, yume, channel, message = _proactive_setup(monkeypatch)

    # Belum lewat ambang idle.
    assert await coordinator.maybe_proactive() is None

    now[0] += 61
    target = await coordinator.maybe_proactive()
    assert target is seika  # rotasi deterministik bot pertama
    await asyncio.sleep(0)
    assert len(seika.initiatives) == 1
    _, used_message, user_name, _, prompt = seika.initiatives[0]
    assert used_message is message
    assert user_name == "Ayu"
    assert "INISIATIF KARAKTER" in prompt
    assert "Seika" in prompt

    # Masih dalam cooldown.
    now[0] += 10
    assert await coordinator.maybe_proactive() is None

    # Cooldown lewat -> bot berikutnya (rotasi).
    now[0] += 300
    assert await coordinator.maybe_proactive() is yume
    await asyncio.sleep(0)
    assert len(yume.initiatives) == 1

    # Kuota per jam (2) habis.
    now[0] += 300
    assert await coordinator.maybe_proactive() is None

    # Lewat satu jam penuh, kuota kembali.
    now[0] += 3600
    assert await coordinator.maybe_proactive() is seika
    await coordinator.close()


async def test_proactive_skip_dm_channel_tanpa_guild_dan_default_off(monkeypatch):
    coordinator, now, seika, _, channel, message = _proactive_setup(monkeypatch)
    channel.guild = None  # bukan channel guild
    now[0] += 61
    assert await coordinator.maybe_proactive() is None

    # Default config: proactive mati.
    coordinator_off = RPGroupCoordinator(enabled=True, proactive_enabled=False)
    monkeypatch.setattr(group_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    coordinator_off.register(FakeBot("seika", "Seika", 10))
    coordinator_off.register(FakeBot("yume", "Yumenoki", 20))
    assert await coordinator_off.maybe_proactive() is None
    await coordinator.close()
    await coordinator_off.close()


class _ReplyBot(FakeBot):
    async def generate_initiative(self, channel, message, user_name, user_persona, prompt):
        self.initiatives.append((channel, message, user_name, user_persona, prompt))
        return f"*menatap {self.card['name']}* Halo, ada apa?"


def _solo_setup(monkeypatch, **kwargs):
    monkeypatch.setattr(group_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    now = [1000.0]
    coordinator = RPGroupCoordinator(
        enabled=True,
        proactive_enabled=True,
        proactive_idle_seconds=60,
        proactive_cooldown=0,
        proactive_max_per_hour=10,
        proactive_check_interval=1,
        clock=lambda: now[0],
        **kwargs,
    )
    seika = _ReplyBot("seika", "Seika", 10)
    coordinator.register(seika)
    coordinator.bind_user(seika)
    channel = FakeChannel([])
    channel.guild = object()
    message = FakeDiscordMessage(FakeAuthor(99, "Ayu"), "Halo", 1)
    message.channel = channel
    coordinator.note_activity(channel, message)
    return coordinator, now, seika, channel, message


async def test_proactive_satu_karakter_berjalan(monkeypatch):
    coordinator, now, seika, _, _ = _solo_setup(monkeypatch)
    now[0] += 61
    assert await coordinator.maybe_proactive() is seika
    await asyncio.sleep(0)
    assert len(seika.initiatives) == 1
    await coordinator.close()


async def test_proactive_satu_karakter_di_dm(monkeypatch):
    coordinator, now, seika, channel, _ = _solo_setup(monkeypatch)
    channel.guild = None
    now[0] += 61
    assert await coordinator.maybe_proactive() is seika
    await asyncio.sleep(0)
    assert len(seika.initiatives) == 1
    await coordinator.close()


async def test_proactive_varian_prompt_berotasi(monkeypatch):
    coordinator, now, seika, _, _ = _solo_setup(monkeypatch)
    for _ in range(3):
        now[0] += 61
        assert await coordinator.maybe_proactive() is seika
        await asyncio.sleep(0)
    prompts = [entry[4] for entry in seika.initiatives]
    assert "INISIATIF KARAKTER" in prompts[0]
    assert "pesan chat" in prompts[1].lower()
    assert "lakukan" in prompts[2].lower()
    await coordinator.close()


async def test_proactive_memicu_event_adegan_random(monkeypatch):
    import random

    coordinator, now, seika, channel, _ = _solo_setup(
        monkeypatch,
        rng=random.Random(1),
        scene_event_chance=1.0,
    )
    now[0] += 61
    await coordinator.maybe_proactive()
    await asyncio.sleep(0)
    assert coordinator.scene.get(channel.id).events
    await coordinator.close()


async def test_proactive_percakapan_antar_karakter(monkeypatch):
    monkeypatch.setattr(group_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    now = [1000.0]
    coordinator = RPGroupCoordinator(
        enabled=True,
        proactive_enabled=True,
        proactive_idle_seconds=60,
        proactive_cooldown=0,
        proactive_max_per_hour=10,
        clock=lambda: now[0],
        pair_every=1,
        scene_events_enabled=False,
    )
    seika = _ReplyBot("seika", "Seika", 10)
    yume = _ReplyBot("yume", "Yumenoki", 20)
    coordinator.register(seika)
    coordinator.register(yume)
    coordinator.bind_user(seika)
    coordinator.bind_user(yume)
    channel = FakeChannel([])
    channel.guild = object()
    message = FakeDiscordMessage(FakeAuthor(99, "Ayu"), "Halo", 1)
    message.channel = channel
    coordinator.note_activity(channel, message)
    now[0] += 61
    assert await coordinator.maybe_proactive() is seika
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert "PERCAKAPAN KARAKTER" in seika.initiatives[0][4]
    assert len(yume.received) == 1
    prompt = yume.received[0][1]
    assert "REAKSI KARAKTER LAIN" in prompt
    await coordinator.close()


async def test_maybe_proactive_sertakan_konteks_adegan_saat_solo(monkeypatch):
    """Inisiatif solo harus menyertakan konteks adegan bila scene telah diatur."""
    monkeypatch.setattr(group_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    now = [1000.0]
    coordinator = RPGroupCoordinator(
        enabled=True,
        proactive_enabled=True,
        proactive_idle_seconds=60,
        proactive_cooldown=0,
        proactive_max_per_hour=10,
        clock=lambda: now[0],
        scene=SceneCoordinator(),
        scene_events_enabled=False,
    )
    seika = _ReplyBot("seika", "Seika", 10)
    coordinator.register(seika)
    coordinator.bind_user(seika)
    channel = FakeChannel([])
    channel.guild = object()
    message = FakeDiscordMessage(FakeAuthor(99, "Ayu"), "Halo", 1)
    message.channel = channel
    coordinator.note_activity(channel, message)
    coordinator.set_scene(channel, location="Kafe", atmosphere="hujan")

    now[0] += 61
    assert await coordinator.maybe_proactive() is seika
    await asyncio.sleep(0)
    assert len(seika.initiatives) == 1
    prompt = seika.initiatives[0][4]
    assert "Kafe" in prompt
    assert "hujan" in prompt
    await coordinator.close()


async def test_maybe_proactive_pasangan_prioritaskan_karakter_aktif_di_adegan(
    monkeypatch,
):
    """Percakapan pasangan proaktif prioritas karakter yang aktif di adegan dan
    menyertakan konteks adegan ke kedua belah pihak."""
    monkeypatch.setattr(group_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    now = [1000.0]
    coordinator = RPGroupCoordinator(
        enabled=True,
        proactive_enabled=True,
        proactive_idle_seconds=60,
        proactive_cooldown=0,
        proactive_max_per_hour=10,
        clock=lambda: now[0],
        pair_every=1,
        scene=SceneCoordinator(),
        scene_events_enabled=False,
    )
    seika = _ReplyBot("seika", "Seika", 10)
    yume = _ReplyBot("yume", "Yumenoki", 20)
    coordinator.register(seika)
    coordinator.register(yume)
    coordinator.bind_user(seika)
    coordinator.bind_user(yume)
    channel = FakeChannel([])
    channel.guild = object()
    message = FakeDiscordMessage(FakeAuthor(99, "Ayu"), "Halo", 1)
    message.channel = channel
    coordinator.note_activity(channel, message)
    coordinator.set_scene(channel, location="Kafe")
    coordinator.note_active_character(channel, "seika")
    coordinator.note_active_character(channel, "yume")

    now[0] += 61
    assert await coordinator.maybe_proactive() is seika
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert "PERCAKAPAN KARAKTER" in seika.initiatives[0][4]
    assert "Kafe" in seika.initiatives[0][4]
    assert len(yume.received) == 1
    assert "Kafe" in yume.received[0][1]
    await coordinator.close()


class _NudgeFakeStore:
    def __init__(self, settings: NudgeSettings):
        self._settings = settings

    def get(self, channel_id):
        return self._settings

    def set(self, channel_id, settings):
        self._settings = settings

    def reset(self, channel_id):
        self._settings = NudgeSettings()

    def apply_to_coordinator(self, channel_id, coordinator):
        coordinator.proactive_enabled = bool(self._settings.enabled)
        freq_map = {"rare": 0.10, "occasional": 0.35, "frequent": 0.60, "very_frequent": 0.85}
        coordinator.scene_event_chance = freq_map.get(
            self._settings.scene_event_frequency, 0.35
        )
        coordinator.pair_every = (
            3 if self._settings.allow_character_to_character else None
        )
        coordinator.proactive_idle_seconds = float(self._settings.idle_seconds)
        coordinator.proactive_cooldown = float(self._settings.cooldown)
        coordinator.proactive_max_per_hour = int(self._settings.max_per_hour)
        coordinator.scene_events_enabled = bool(
            self._settings.allow_random_scene_events
        )

    def initiative_probability(self, channel_id):
        from core.nudge_settings import TALKATIVENESS_PROBABILITY

        settings = self._settings
        t = settings.talkativeness
        if t == "custom" and settings.talkativeness_value is not None:
            return max(0.0, min(1.0, float(settings.talkativeness_value) / 100.0))
        return TALKATIVENESS_PROBABILITY.get(t, TALKATIVENESS_PROBABILITY["balanced"])

    def scene_event_chance(self, channel_id):
        from core.nudge_settings import SCENE_EVENT_FREQUENCY_CHANCE

        return SCENE_EVENT_FREQUENCY_CHANCE.get(
            self._settings.scene_event_frequency,
            SCENE_EVENT_FREQUENCY_CHANCE["occasional"],
        )


def test_apply_nudge_settings_sets_coordinator_params():
    store = _NudgeFakeStore(NudgeSettings(
        enabled=True, talkativeness="very_talkative",
        scene_event_frequency="frequent",
        allow_character_to_character=True,
        allow_character_to_user=True,
        allow_solo_activity=True,
        allow_random_scene_events=True,
        idle_seconds=120.0, cooldown=200.0, max_per_hour=2,
    ))
    group = RPGroupCoordinator(enabled=True, nudge_store=store)
    group.apply_nudge_settings(12345)
    assert group.proactive_enabled is True
    assert group.scene_event_chance == 0.60  # frequent
    assert group.proactive_idle_seconds == 120.0
    assert group.proactive_cooldown == 200.0
    assert group.proactive_max_per_hour == 2


def test_global_env_false_forces_proactive_off():
    store = _NudgeFakeStore(NudgeSettings(enabled=True))
    group = RPGroupCoordinator(enabled=True, nudge_store=store)
    group.apply_nudge_settings(12345, global_proactive_enabled=False)
    assert group.proactive_enabled is False


class _FixedRng:
    def __init__(self, value: float):
        self.value = value

    def random(self) -> float:
        return self.value

    def choice(self, seq):
        return seq[0] if seq else None


async def test_maybe_proactive_aplikasikan_nudge_override_idle_seconds(monkeypatch):
    """maybe_proactive harus menerapkan override idle_seconds dari Nudge per-channel,
    bukan hanya default boot dari .env."""
    monkeypatch.setattr(group_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    now = [1000.0]
    store = _NudgeFakeStore(NudgeSettings(
        enabled=True, talkativeness="very_talkative",
        idle_seconds=60.0, cooldown=0.0, max_per_hour=10,
    ))
    coordinator = RPGroupCoordinator(
        enabled=True,
        proactive_enabled=True,
        proactive_idle_seconds=180.0,  # default boot dari .env
        proactive_cooldown=0.0,
        proactive_max_per_hour=10,
        clock=lambda: now[0],
        rng=_FixedRng(0.0),  # selalu lolos roll probabilitas (deterministik)
        nudge_store=store,
    )
    seika = FakeBot("seika", "Seika", 10)
    coordinator.register(seika)
    coordinator.bind_user(seika)
    channel = FakeChannel([])
    channel.guild = object()
    message = FakeDiscordMessage(FakeAuthor(99, "Ayu"), "Halo", 1)
    message.channel = channel
    coordinator.note_activity(channel, message)

    # 61 detik: default boot 180 belum eligible, tapi override Nudge 60 sudah eligible.
    now[0] += 61
    target = await coordinator.maybe_proactive()
    assert target is seika
    await asyncio.sleep(0)
    assert len(seika.initiatives) == 1
    await coordinator.close()


async def test_maybe_proactive_talkativeness_probability_mencegah_inisiatif(monkeypatch):
    """Talkativeness 'silent' (prob 0.05) dengan rng=1.0 harus mencegah inisiatif
    meski channel sudah eligible (idle/cooldown/kuota terpenuhi)."""
    monkeypatch.setattr(group_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    now = [1000.0]
    store = _NudgeFakeStore(NudgeSettings(
        enabled=True, talkativeness="silent",  # probabilitas 0.05
        idle_seconds=60.0, cooldown=0.0, max_per_hour=10,
    ))
    coordinator = RPGroupCoordinator(
        enabled=True,
        proactive_enabled=True,
        proactive_idle_seconds=60.0,
        proactive_cooldown=0.0,
        proactive_max_per_hour=10,
        clock=lambda: now[0],
        rng=_FixedRng(1.0),  # selalu gagal roll probabilitas
        nudge_store=store,
    )
    seika = FakeBot("seika", "Seika", 10)
    coordinator.register(seika)
    coordinator.bind_user(seika)
    channel = FakeChannel([])
    channel.guild = object()
    message = FakeDiscordMessage(FakeAuthor(99, "Ayu"), "Halo", 1)
    message.channel = channel
    coordinator.note_activity(channel, message)

    now[0] += 61  # lewat ambang idle
    assert await coordinator.maybe_proactive() is None
    assert len(seika.initiatives) == 0
    await coordinator.close()


async def test_maybe_proactive_talkativeness_tidak_bypass_cooldown(monkeypatch):
    """Talkativeness sangat tinggi tidak boleh melewati batas keras cooldown."""
    monkeypatch.setattr(group_module, "load_user_persona", lambda *a, **k: ("Ayu", ""))
    now = [1000.0]
    store = _NudgeFakeStore(NudgeSettings(
        enabled=True, talkativeness="very_talkative",  # probabilitas 0.95
        idle_seconds=60.0, cooldown=300.0, max_per_hour=10,
    ))
    coordinator = RPGroupCoordinator(
        enabled=True,
        proactive_enabled=True,
        proactive_idle_seconds=60.0,
        proactive_cooldown=300.0,
        proactive_max_per_hour=10,
        clock=lambda: now[0],
        rng=_FixedRng(0.0),  # selalu lolos probabilitas
        nudge_store=store,
    )
    seika = FakeBot("seika", "Seika", 10)
    coordinator.register(seika)
    coordinator.bind_user(seika)
    channel = FakeChannel([])
    channel.guild = object()
    message = FakeDiscordMessage(FakeAuthor(99, "Ayu"), "Halo", 1)
    message.channel = channel
    coordinator.note_activity(channel, message)

    now[0] += 61  # lewat idle
    assert await coordinator.maybe_proactive() is seika
    await asyncio.sleep(0)
    assert len(seika.initiatives) == 1

    # Masih dalam cooldown (300 detik), meski talkativeness sangat tinggi.
    now[0] += 10
    assert await coordinator.maybe_proactive() is None
    assert len(seika.initiatives) == 1  # tidak bertambah
    await coordinator.close()


def test_find_targets_prioritizes_mention_over_name():
    """Saat ada mention Discord yang cocok karakter terdaftar, gunakan HANYA
    mention tersebut, bukan semua nama yang muncul dalam teks."""
    coordinator = RPGroupCoordinator(enabled=True, cooldown=0, max_targets=2)
    yume = FakeBot("yume", "Yumenoki", 30)  # sumber, tidak disebut
    rena = FakeBot("rena", "Rena", 10)
    seika = FakeBot("seika", "Seika", 20)
    coordinator.register(yume)
    coordinator.register(rena)
    coordinator.register(seika)
    coordinator.bind_user(yume)
    coordinator.bind_user(rena)
    coordinator.bind_user(seika)

    # Yume sebagai sumber. Text menyebut Rena lewat mention <@10> tapi juga
    # mengandung nama "Seika". Hanya Rena yang harus menjadi target.
    text = "<@10> hai, tolong bicara dengan Seika"

    targets = coordinator._find_targets(yume, text, frozenset())

    assert len(targets) == 1, f"expected 1 target (Rena via mention), got {len(targets)}: {[t.char_id for t in targets]}"
    assert targets[0].char_id == "rena"


def test_find_targets_falls_back_to_name_when_no_mention():
    """Tanpa mention, nama karakter dalam teks masih digunakan sebagai target."""
    coordinator = RPGroupCoordinator(enabled=True, cooldown=0, max_targets=2)
    rena = FakeBot("rena", "Rena", 10)
    seika = FakeBot("seika", "Seika", 20)
    coordinator.register(rena)
    coordinator.register(seika)
    coordinator.bind_user(rena)
    coordinator.bind_user(seika)

    text = "Rena, tolong bicara dengan Seika"

    targets = coordinator._find_targets(rena, text, frozenset())

    char_ids = {t.char_id for t in targets}
    assert char_ids == {"seika"}, f"expected only Seika (name match), got {char_ids}"
