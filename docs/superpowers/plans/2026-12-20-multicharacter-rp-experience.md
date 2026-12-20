# Multi-Character RP Experience Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Menghidupkan roleplay multi-karakter (dan satu karakter) dengan scene adegan bersama per channel, percakapan antar-karakter, event adegan acak, dan inisiatif karakter mandiri.

**Architecture:** `core/scene.py` menyimpan state adegan per channel dan event acak. `core/group.py` (`RPGroupCoordinator`) memegang scene, mengelola inisiatif proaktif 1+ karakter, rotasi varian prompt, dan percakapan pasangan karakter. `core/bot.py` menyuntikkan konteks scene ke generate. `commands/roleplay.py` (`!scene`) dan `commands/qol.py` (`!event`) mengekspos kontrol adegan.

**Tech Stack:** Python 3.15, pytest + pytest-asyncio (auto mode), discord.py, httpx.

**Spec:** `docs/superpowers/specs/2026-12-20-multicharacter-rp-experience-design.md`

## Global Constraints

- Baseline suite: `python -m pytest -q` (root) dan `cd bridge && python -m pytest tests -q` (15 passed) harus tetap hijau.
- `python -m py_compile` pada semua file yang disentuh; tidak ada circular import.
- Jangan menyentuh `bridge/`.
- Tidak ada secret baru; verifikasi `python -m tools.scan_secrets .` sebelum selesai.
- Update `.env.example`, `README.md`, `docs/roadmap.md` bila ada config/perilaku baru.
- Nama branch: `feat/roadmap-update` (dibuat dari `main`).

## Review Focus

- State scene JSON korup/legacy (field salah tipe) → `normalize_scene` tidak boleh crash dan membuang entri rusak. Test di Task 1.
- Channel id diberikan sebagai `int` atau `str` → `SceneCoordinator` memakai key yang sama. Test di Task 2.
- `group` lama/fake tanpa `scene_context` → `CharacterBot` tidak boleh crash (guard `getattr`). Test di Task 3.
- Test proaktif lama (2 bot) tidak boleh flaky karena keputusan acak → percakapan pasangan memakai rotasi deterministik, bukan RNG. Test di Task 4.
- Channel tanpa guild: multi-bot harus skip (perilaku lama), satu karakter di DM boleh inisiatif. Test di Task 4.
- `!scene` tanpa argumen tidak boleh memanggil `kirim_dan_balas`. Test di Task 5.
- Deskripsi event kosong/spasi ditolak, bukan menambah event kosong. Test di Task 5.

---

### Task 1: Scene state core (`core/scene.py`)

**Files:**
- Create: `core/scene.py`
- Test: `tests/test_scene.py`

**Interfaces:**
- Consumes: none
- Produces:
  - `SCENE_EVENT_TEMPLATES: tuple[str, ...]`
  - `MAX_SCENE_EVENTS = 8`, `MAX_SCENE_FIELD_LEN = 200`, `MAX_ACTIVE_CHARACTERS = 12`
  - `@dataclass class SceneEvent: description: str; kind: str = "ambient"` with `as_dict() -> dict[str, str]`
  - `@dataclass class SceneState: location: str = ""; time_of_day: str = ""; atmosphere: str = ""; active_characters: list[str] = field(default_factory=list); events: list[SceneEvent] = field(default_factory=list)` with `as_dict() -> dict[str, Any]`
  - `normalize_scene(raw: Any) -> SceneState`
  - `format_scene_context(scene: Any) -> str`
  - `record_event(scene: SceneState, description: str, kind: str = "ambient") -> SceneEvent | None`
  - `generate_random_event(rng: Any = None) -> SceneEvent`

- [ ] **Step 1: Write failing tests** in `tests/test_scene.py`

```python
import random

from core.scene import (
    MAX_SCENE_EVENTS,
    SCENE_EVENT_TEMPLATES,
    SceneEvent,
    SceneState,
    format_scene_context,
    generate_random_event,
    normalize_scene,
    record_event,
)


def test_normalize_scene_mengabaikan_input_rusak():
    scene = normalize_scene(
        {
            "location": "  Kafe  ",
            "active_characters": ["seika", "seika", 3, ""],
            "events": [{"description": "Lampu mati"}, {"description": "  "}, "bukan dict"],
        }
    )
    assert scene.location == "Kafe"
    assert scene.active_characters == ["seika", "3"]
    assert [event.description for event in scene.events] == ["Lampu mati"]
    assert normalize_scene(None).location == ""
    assert normalize_scene("rusak").location == ""


def test_format_scene_context_kosong_dan_berisi():
    assert format_scene_context(SceneState()) == ""
    scene = SceneState(
        location="Kafe",
        time_of_day="malam",
        atmosphere="hujan",
        active_characters=["Seika", "Ren"],
        events=[SceneEvent("Lampu mati")],
    )
    text = format_scene_context(scene)
    assert "[SCENE ADEGAN BERSAMA]" in text
    assert "Lokasi: Kafe" in text
    assert "Waktu: malam" in text
    assert "Suasana: hujan" in text
    assert "Karakter aktif: Seika, Ren" in text
    assert "Lampu mati" in text


def test_record_event_menyimpan_dan_membatasi():
    scene = SceneState()
    for i in range(MAX_SCENE_EVENTS + 2):
        record_event(scene, f"event {i}")
    assert len(scene.events) == MAX_SCENE_EVENTS
    assert scene.events[-1].description == f"event {MAX_SCENE_EVENTS + 1}"
    assert record_event(scene, "   ") is None


def test_generate_random_event_deterministik():
    a = generate_random_event(random.Random(7))
    b = generate_random_event(random.Random(7))
    assert a == b
    assert a.description in SCENE_EVENT_TEMPLATES
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_scene.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'core.scene'`.

- [ ] **Step 3: Implement `core/scene.py` (core data + formatting + random event)**

Use `_clean(value, limit)` to normalize whitespace/string. `normalize_scene` accepts `SceneState` or `dict`; ignores invalid entries. `format_scene_context` returns `""` when location/time/atmosphere/active_characters/events all empty; otherwise block starting `[SCENE ADEGAN BERSAMA]` listing non-empty fields and last events (oldest→newest) with bullet lines. `record_event` appends and trims to last `MAX_SCENE_EVENTS`. `generate_random_event` uses `rng or random` and `rng.choice(SCENE_EVENT_TEMPLATES)`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_scene.py -q`
Expected: PASS (4 passed).

- [ ] **Step 5: Commit**

```bash
git add core/scene.py tests/test_scene.py
git commit -m "add shared scene state core"
```

---

### Task 2: `SceneCoordinator` per channel + persistence + random event trigger

**Files:**
- Modify: `core/scene.py`
- Test: `tests/test_scene.py`

**Interfaces:**
- Consumes: Task 1 `SceneState`, `SceneEvent`, `record_event`, `generate_random_event`, `format_scene_context`
- Produces:
  - `class SceneCoordinator: __init__(self, state_path: Optional[Path] = None)`
  - `get(self, channel_id: Any) -> SceneState`
  - `set_scene(self, channel_id: Any, *, location: str | None = None, time_of_day: str | None = None, atmosphere: str | None = None) -> SceneState`
  - `add_active(self, channel_id: Any, char_id: str) -> SceneState`
  - `set_active(self, channel_id: Any, char_ids: Iterable[str]) -> SceneState`
  - `push_event(self, channel_id: Any, description: str, kind: str = "ambient") -> SceneEvent | None`
  - `context(self, channel_id: Any) -> str`
  - `trigger_random_event(self, channel_id: Any, rng: Any = None) -> SceneEvent`
  - `maybe_random_event(self, channel_id: Any, *, rng: Any = None, chance: float | None = None, enabled: bool | None = None) -> Optional[SceneEvent]`

- [ ] **Step 1: Write failing tests** (append to `tests/test_scene.py`)

```python
from core.scene import SceneCoordinator


def test_scene_coordinator_per_channel_terisolasi():
    coord = SceneCoordinator()
    coord.set_scene(1, location="Kafe", time_of_day="malam", atmosphere="hujan")
    coord.add_active(1, "seika")
    coord.push_event(1, "Lampu mati")
    assert coord.get(1).location == "Kafe"
    assert coord.get("1").location == "Kafe"
    assert coord.get(2).location == ""
    assert coord.get(1).active_characters == ["seika"]
    assert "Lampu mati" in coord.context(1)
    assert coord.context(2) == ""


def test_scene_coordinator_persist_dan_reload(tmp_path):
    path = tmp_path / "scenes.json"
    coord = SceneCoordinator(path)
    coord.set_scene("555", location="Kafe")
    coord.push_event("555", "Hujan turun")
    reloaded = SceneCoordinator(path)
    assert reloaded.get("555").location == "Kafe"
    assert reloaded.get("555").events[-1].description == "Hujan turun"


def test_maybe_random_event_mengikuti_chance_dan_enabled():
    coord = SceneCoordinator()
    assert coord.maybe_random_event(1, chance=0.0) is None
    assert coord.maybe_random_event(1, chance=1.0, enabled=False) is None
    event = coord.maybe_random_event(1, chance=1.0, rng=random.Random(1))
    assert event is not None
    assert coord.get(1).events[-1].description == event.description
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_scene.py -q`
Expected: FAIL with `ImportError: cannot import name 'SceneCoordinator'`.

- [ ] **Step 3: Implement `SceneCoordinator` in `core/scene.py`**

Normalize key via `str(channel_id)`. Persist with `StateStore` under `{"scenes": {key: scene.as_dict()}}` when `state_path` is not None; load on `__init__`. `get` returns the live `SceneState` for the key (creating empty if absent). `push_event` delegates `record_event` and saves when an event was added. `maybe_random_event` reads `SCENE_EVENTS_ENABLED`/`SCENE_EVENT_CHANCE` from `core.config` when args are None (import inside function to avoid circular import), returns `None` when disabled or roll fails, else calls `trigger_random_event`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_scene.py -q`
Expected: PASS (7 passed).

- [ ] **Step 5: Commit**

```bash
git add core/scene.py tests/test_scene.py
git commit -m "add per-channel scene coordinator and random events"
```

---

### Task 3: Group coordinator scene integration + bot prompt injection + active characters

**Files:**
- Modify: `core/group.py`, `core/bot.py`
- Test: `tests/test_scene_integration.py`

**Interfaces:**
- Consumes: Task 2 `SceneCoordinator`, `SceneState`, `SceneEvent`
- Produces on `RPGroupCoordinator`:
  - `__init__(..., scene: Optional[SceneCoordinator] = None)` sets `self.scene = scene or SceneCoordinator()`
  - `scene_context(self, channel: Any) -> str`
  - `set_scene(self, channel: Any, *, location=None, time_of_day=None, atmosphere=None) -> SceneState`
  - `push_scene_event(self, channel: Any, description: str, kind: str = "ambient") -> SceneEvent | None`
  - `trigger_random_scene_event(self, channel: Any, rng: Any = None) -> SceneEvent`
  - `note_active_character(self, channel: Any, char_id: str) -> None`

- [ ] **Step 1: Write failing tests** in `tests/test_scene_integration.py`

```python
import asyncio
from types import SimpleNamespace

import core.bot as bot_module
from core.bot import CharacterBot
from core.group import RPGroupCoordinator
from core.scene import SceneCoordinator


class _Typing:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class _Sent:
    def __init__(self, content=None, **kwargs):
        self.content = content
        self.kwargs = kwargs
        self.deleted = False

    async def edit(self, content=None, **kwargs):
        self.content = content

    async def delete(self):
        self.deleted = True


class _Channel:
    def __init__(self):
        self.id = 777

    def typing(self):
        return _Typing()


class _Message:
    def __init__(self):
        self.id = 888
        self.channel = _Channel()
        self.replies = []

    async def reply(self, content=None, **kwargs):
        sent = _Sent(content, **kwargs)
        self.replies.append(sent)
        return sent


class _Session:
    async def ensure_ready(self, user_name, user_persona):
        return "chat_1"


class _Bridge:
    def __init__(self):
        self.extra_instructions = []

    async def kirim_pesan(self, chat_id, user_name, prompt_text):
        return None

    async def generate_balasan_stream(
        self, chat_id, char_name, extra_instruction="", on_token=None
    ):
        self.extra_instructions.append(extra_instruction)
        return "Halo"

    async def generate_balasan(self, chat_id, char_name, extra_instruction=""):
        self.extra_instructions.append(extra_instruction)
        return "Halo"


class _Group:
    def __init__(self, scene_text="SCENE KONTEKS"):
        self.scene_text = scene_text

    async def collect_context(self, bot, channel, exclude_message_id=None):
        return ""

    def scene_context(self, channel):
        return self.scene_text

    def maybe_schedule_reactions(self, *args, **kwargs):
        return []


def _bot(bridge, group=None):
    bot = object.__new__(CharacterBot)
    bot.char_id = "seika"
    bot.card = {"name": "Seika"}
    bot.bridge = bridge
    bot.session = _Session()
    bot.group = group
    bot.turn_lock = asyncio.Lock()
    bot._last_reply_messages = {}
    bot._active_views = {}
    return bot


async def test_kirim_dan_balas_menyertakan_scene_context(monkeypatch):
    monkeypatch.setattr(bot_module, "dialogue_length_instruction", lambda: "")
    bridge = _Bridge()
    bot = _bot(bridge, group=_Group())
    await CharacterBot.kirim_dan_balas(bot, _Message(), "Halo", "Ayu", "")
    assert "SCENE KONTEKS" in bridge.extra_instructions[-1]


async def test_kirim_dan_balas_aman_tanpa_scene_context_di_group_lama(monkeypatch):
    monkeypatch.setattr(bot_module, "dialogue_length_instruction", lambda: "")

    class _OldGroup:
        async def collect_context(self, bot, channel, exclude_message_id=None):
            return ""

        def maybe_schedule_reactions(self, *args, **kwargs):
            return []

    bridge = _Bridge()
    bot = _bot(bridge, group=_OldGroup())
    await CharacterBot.kirim_dan_balas(bot, _Message(), "Halo", "Ayu", "")
    assert bridge.extra_instructions[-1] == ""


def test_group_scene_methods_dan_note_active_character():
    coordinator = RPGroupCoordinator(enabled=True, scene=SceneCoordinator())
    channel = SimpleNamespace(id=321)
    coordinator.note_active_character(channel, "seika")
    coordinator.set_scene(channel, location="Kafe", time_of_day="malam", atmosphere="hujan")
    coordinator.push_scene_event(channel, "Lampu mati")
    assert coordinator.scene.get(321).location == "Kafe"
    assert coordinator.scene.get(321).active_characters == ["seika"]
    context = coordinator.scene_context(channel)
    assert "Kafe" in context and "Lampu mati" in context
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_scene_integration.py -q`
Expected: FAIL (`_Group.scene_context` not called / `RPGroupCoordinator` unexpected keyword `scene`).

- [ ] **Step 3: Implement integration**

In `core/group.py`: import `SceneCoordinator`, `SceneState`, `SceneEvent`; add `scene` kwarg and the five methods (channel id via `getattr(channel, "id", channel)`). In `core/bot.py`: in `kirim_dan_balas` build `scene_context` via `getattr(self.group, "scene_context", None)` guarded by callable; add to `extra_parts` (before `group_context`). In `generate_initiative` add same scene context to `extra_parts`. In `on_message` after `note_activity`, call `note_active_character = getattr(self.group, "note_active_character", None)` if callable with `(message.channel, self.char_id)`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_scene_integration.py tests/test_bot_streaming.py tests/test_group.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add core/group.py core/bot.py tests/test_scene_integration.py
git commit -m "inject shared scene context into RP prompts"
```

---

### Task 4: Proactive 1+ characters, prompt variants, scene events, pair conversations

**Files:**
- Modify: `core/config.py`, `core/group.py`
- Test: `tests/test_group.py`

**Interfaces:**
- Consumes: Task 2 `SceneCoordinator.maybe_random_event`, Task 3 scene methods
- Produces:
  - Config: `SCENE_EVENTS_ENABLED` (default `True`), `SCENE_EVENT_CHANCE` (default `0.35`), `PROACTIVE_PAIR_EVERY` (default `3`); `GROUP_PROACTIVE_ENABLED` default `True`
  - `RPGroupCoordinator.__init__(..., scene=None, rng=None, scene_events_enabled=None, scene_event_chance=None, pair_every=None)`
  - `PROACTIVE_PROMPT`, `PROACTIVE_TEXT_PROMPT`, `PROACTIVE_SOLO_PROMPT`, `PROACTIVE_PAIR_PROMPT`
  - `maybe_proactive(now=None)` works with `len(self._bots) >= 1` and is not gated by `self.enabled`
  - `start_proactive()` works with `len(self._bots) >= 1`
  - `_run_initiative(target, channel, message, variant="invite")`
  - `_run_pair_conversation(source, target, channel, message)`

- [ ] **Step 1: Write failing tests** (append to `tests/test_group.py`)

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_group.py -q`
Expected: FAIL (proactive needs ≥2 bots; no `rng`/`pair_every` kwargs; prompts missing).

- [ ] **Step 3: Implement**

In `core/config.py` add the three new env vars and change `GROUP_PROACTIVE_ENABLED` default to `True`. In `core/group.py`:
- Add the four prompt constants (all start with `[INISIATIF KARAKTER]`; text variant includes `pesan chat`; solo includes `lakukan`; pair includes `PERCAKAPAN KARAKTER` and mentions target name).
- Add constructor kwargs + state: `self._rng = rng or random`, `self.scene_events_enabled`, `self.scene_event_chance`, `self.pair_every`, `self._proactive_round = 0`, `self._prompt_cursor = 0`.
- `note_activity` records any channel with an id (no DM early-return).
- `_eligible_proactive_channel`: allow guild-less channel only when `len(self._bots) <= 1`; keep multi-bot guild-only skip.
- `start_proactive`: `if not self.proactive_enabled or len(self._bots) < 1: return`.
- `maybe_proactive`: remove `self.enabled` and `< 2` gates; increment `_proactive_round`; if scene events enabled call `self.scene.maybe_random_event(channel_id, rng=self._rng, chance=self.scene_event_chance, enabled=True)`; if `len(ready) >= 2` and `self.pair_every` and `_proactive_round % self.pair_every == 0`, pick other bot deterministically and schedule `_run_pair_conversation`, else pick variant by rotation (`invite`, `text`, `solo`) and schedule `_run_initiative(target, channel, message, variant)`.
- `_run_initiative` builds prompt per variant with `{name}`/`{user}`.
- `_run_pair_conversation` calls `source.generate_initiative(...)` with pair prompt; if reply truthy, calls `target.kirim_dan_balas(sent, reaction_prompt, user_name, user_persona, format_rp=True, group_depth=1, group_visited=frozenset({source.char_id}), notify_group=True)` where `sent` is `source._last_reply_messages.get(channel.id)` or `message`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_group.py -q`
Expected: PASS (all old + new tests).

- [ ] **Step 5: Commit**

```bash
git add core/config.py core/group.py tests/test_group.py
git commit -m "add solo proactive variants, scene events, and character conversations"
```

---

### Task 5: `!scene` enhancement, `!event` command, router + help

**Files:**
- Modify: `commands/roleplay.py`, `commands/qol.py`, `commands/router.py`, `ui/help.py`
- Test: `tests/test_scene_commands.py`

**Interfaces:**
- Consumes: Task 3 `RPGroupCoordinator` scene methods
- Produces:
  - `commands.roleplay.handle_roleplay_command` handles `!scene` with no arg (show scene) and arg (`lokasi | waktu | suasana` or plain text)
  - `commands.qol.handle_event_command(bot, message, arg, user_name, user_persona) -> None`
  - Router: `"!event"` in `ALL_COMMANDS`, dispatched to `handle_event_command`

- [ ] **Step 1: Write failing tests** in `tests/test_scene_commands.py`

```python
from types import SimpleNamespace

from commands.qol import handle_event_command
from commands.roleplay import handle_roleplay_command
from commands.router import ALL_COMMANDS
from core.group import RPGroupCoordinator
from core.scene import SceneCoordinator


class _Session:
    def __init__(self):
        self.state = {"world_state": {"location": "", "time_of_day": "", "atmosphere": ""}}

    def set_world_state(self, **fields):
        self.state["world_state"].update(
            {k: v for k, v in fields.items() if v is not None}
        )
        return self.state["world_state"]


class _Msg:
    def __init__(self):
        self.replies = []
        self.channel = SimpleNamespace(id=555)

    async def reply(self, content=None, **kwargs):
        self.replies.append(content)
        return SimpleNamespace(id=1)


class _Bot:
    def __init__(self):
        self.card = {"name": "Seika"}
        self.session = _Session()
        self.group = RPGroupCoordinator(enabled=True, scene=SceneCoordinator())
        self.calls = []

    async def kirim_dan_balas(self, message, prompt, user_name, user_persona, **kwargs):
        self.calls.append(prompt)
        return "ok"


async def test_scene_command_menampilkan_dan_mengatur_scene():
    bot = _Bot()
    msg = _Msg()
    await handle_roleplay_command(
        bot, msg, "!scene", "Kafe | malam | hujan", "Ayu", ""
    )
    scene = bot.group.scene.get(555)
    assert scene.location == "Kafe"
    assert scene.time_of_day == "malam"
    assert scene.atmosphere == "hujan"
    assert bot.session.state["world_state"]["location"] == "Kafe"
    assert bot.calls and "SCENE CHANGE" in bot.calls[-1]
    calls_before = len(bot.calls)
    await handle_roleplay_command(bot, msg, "!scene", "", "Ayu", "")
    assert "Kafe" in msg.replies[-1]
    assert len(bot.calls) == calls_before


async def test_event_command_manual_random_dan_tampil():
    bot = _Bot()
    msg = _Msg()
    await handle_event_command(bot, msg, "Lampu mati", "Ayu", "")
    scene = bot.group.scene.get(555)
    assert scene.events[-1].description == "Lampu mati"
    assert bot.calls and "EVENT ADEGAN" in bot.calls[-1]
    await handle_event_command(bot, msg, "random", "Ayu", "")
    assert len(scene.events) == 2
    await handle_event_command(bot, msg, "", "Ayu", "")
    assert "Lampu mati" in msg.replies[-1]
    await handle_event_command(bot, msg, "   ", "Ayu", "")
    assert len(bot.group.scene.get(555).events) == 2


def test_router_memuat_event_command():
    assert "!event" in ALL_COMMANDS
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_scene_commands.py -q`
Expected: FAIL (`ImportError` for `handle_event_command`; `!event` not in `ALL_COMMANDS`).

- [ ] **Step 3: Implement**

- `commands/roleplay.py`: handle `!scene` before the empty-arg check. No arg → reply with `group.scene_context(message.channel)` when non-empty, else existing example; do not call `kirim_dan_balas`. With arg → parse `|` into `location`, `time_of_day`, `atmosphere` (or `location`+`atmosphere` = arg), call `group.set_scene(message.channel, **fields)` if available, `_perbarui_world_state(bot, **fields)`, then existing `kirim_dan_balas` with `[SCENE CHANGE: ...]`.
- `commands/qol.py`: add `handle_event_command`: missing group/scene → reply `*Adegan belum tersedia.*`; empty/`list`/`lihat` → reply scene context or `*Belum ada event adegan.*`; `random`/`acak` → `group.trigger_random_scene_event(message.channel)`; else `group.push_scene_event(message.channel, text, kind="manual")` (reject empty). For manual/random, call `bot.kirim_dan_balas(message, f"[EVENT ADEGAN: {event.description}. Reaksi natural sebagai karakter pada event ini.]", user_name, user_persona)`.
- `commands/router.py`: import and add `"!event"` to `ALL_COMMANDS`, dispatch `elif cmd == "!event": await handle_event_command(bot, message, arg, user_name, user_persona)`.
- `ui/help.py`: add `!event` docs and mention `!scene` shared scene.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_scene_commands.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add commands/roleplay.py commands/qol.py commands/router.py ui/help.py tests/test_scene_commands.py
git commit -m "add scene and event commands for shared roleplay scene"
```

---

### Task 6: App wiring + config + docs + roadmap

**Files:**
- Modify: `core/app.py`, `.env.example`, `README.md`, `docs/roadmap.md`

**Interfaces:**
- Consumes: Task 3 `SceneCoordinator` persistence, Task 4 config
- Produces: coordinator always created (1+ bot), scene persisted to `HISTORY_DIR / "scenes.json"`, proactive started for single character too.

- [ ] **Step 1: Update `core/app.py`**

Always create `group = RPGroupCoordinator(enabled=GROUP_RP_ENABLED, scene=SceneCoordinator(HISTORY_DIR / "scenes.json"))` (remove `if len(entries) > 1` guard). Import `SceneCoordinator` from `core.scene`. Keep `if group is not None:` calls (they always run). `group.start_proactive()` now starts for 1+ bots.

- [ ] **Step 2: Update `.env.example`**

- `GROUP_PROACTIVE_ENABLED=true` (comment: berlaku untuk 1+ karakter, termasuk DM satu karakter).
- Add:
  ```
  # Scene adegan bersama & event acak (berlaku 1+ karakter)
  SCENE_EVENTS_ENABLED=true
  SCENE_EVENT_CHANCE=0.35
  PROACTIVE_PAIR_EVERY=3
  ```

- [ ] **Step 3: Update `README.md`**

Document: shared scene per channel (`!scene [lokasi | waktu | suasana]`, `!event [random|<deskripsi>]`), character-to-character reactions and proactive pair conversations, single-character/DM proactive initiatives (invite/text/solo), new env vars.

- [ ] **Step 4: Update `docs/roadmap.md`**

Add archive line for this feature with the new commits and update baseline test count in DoD to the actual passing count.

- [ ] **Step 5: Verify**

Run: `python -m pytest -q` and `cd bridge && python -m pytest tests -q`; `python -m py_compile core/scene.py core/group.py core/bot.py core/config.py core/app.py commands/roleplay.py commands/qol.py commands/router.py ui/help.py`; `python -m tools.scan_secrets .`
Expected: all green / exit 0.

- [ ] **Step 6: Commit**

```bash
git add core/app.py .env.example README.md docs/roadmap.md docs/superpowers/specs/2026-12-20-multicharacter-rp-experience-design.md docs/superpowers/plans/2026-12-20-multicharacter-rp-experience.md
git commit -m "wire multi-character scene experience and update docs"
```

---

## Closing Notes

- Final whole-branch review must check all `Review Focus` lines and the `Ruling:` ledger entries.
- Ruling: branch `feat/roadmap-update` dibuat dari `main` (PR #1 `feat/roadmap-updates` sudah merged) — cost if wrong: branch naming mismatch with user expectation.
