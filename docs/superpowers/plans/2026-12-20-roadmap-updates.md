# Roadmap Updates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement every remaining item in `docs/roadmap.md` (Phase A–D) and keep the roadmap, README, SECURITY, and `.env.example` in sync as items complete.

**Architecture:** Each roadmap item is a self-contained task that adds a focused module/tool, wires it into the existing core/commands, adds tests first, and removes the finished item from `docs/roadmap.md`. Existing behavior (especially `core/rpg_state.py` wrappers and legacy memory) stays backward compatible.

**Tech Stack:** Python 3.11+ (env runs 3.15), pytest + pytest-asyncio, discord.py, httpx, stdlib only for new tools.

**Spec:** `docs/roadmap.md`

## Global Constraints

- `python -m pytest -q` must pass (baseline: 231 passed) plus new tests; bridge tests (`cd bridge && python -m pytest tests -q`, baseline 15) when `bridge/` exists.
- `python -m py_compile` on every touched file; no circular imports.
- Update `.env.example`, `README.md`, `docs/roadmap.md`, and `SECURITY.md` when config/behavior is new; remove completed items from `docs/roadmap.md`.
- No token/secret may enter git; run the secret scanner before finishing.
- Do not modify `bridge/` unless a task explicitly names it (none here do).

## Review Focus

- Legacy unstructured memory and existing `apply_*_effects` results must not regress when the topic/emotion modules are added.
- Empty/malformed inputs (empty memory, missing state JSON, corrupt backup checksum, unknown language/archetype) must not crash: return a safe default or clear error.
- Character-name sanitization must block path traversal (`../`, slashes, colons) for the generator and prompt playground.
- Stream cancellation must never trigger a retry or duplicate assistant message, and `cancel_active` must run before acquiring the turn lock.
- SQLite files must be backed up with the SQLite backup API (WAL-safe), not copied raw.

---

### Task 1: §4.1 Secret scanning

**Files:**
- Create: `tools/scan_secrets.py`
- Create: `.github/workflows/secret-scan.yml`
- Modify: `SECURITY.md`
- Test: `tests/test_secret_scan.py`

**Interfaces:**
- Produces: `tools.scan_secrets.SECRET_PATTERNS: dict[str, re.Pattern[str]]`, `scan_text(text: str) -> list[tuple[int, str]]` (line number, rule name), `scan_paths(paths: Iterable[Path]) -> list[dict[str, Any]]` (keys `path`, `line`, `rule`), `main(argv: list[str] | None = None) -> int` (0 clean, 1 findings).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_secret_scan.py
from pathlib import Path
from tools import scan_secrets

FAKE_DISCORD = "M" + "a" * 23 + "." + "b" * 6 + "." + "c" * 27


def test_scan_text_detects_discord_token():
    findings = scan_secrets.scan_text(f"token={FAKE_DISCORD}\n")
    assert any(rule == "discord_token" for _, rule in findings)


def test_env_example_has_no_secret_findings():
    text = Path(".env.example").read_text(encoding="utf-8")
    assert scan_secrets.scan_text(text) == []


def test_scan_paths_and_main_exit_codes(tmp_path):
    bad = tmp_path / "bad.txt"
    bad.write_text(f"discord={FAKE_DISCORD}\n", encoding="utf-8")
    clean = tmp_path / "clean.txt"
    clean.write_text("halo dunia\n", encoding="utf-8")
    assert scan_secrets.main([str(clean)]) == 0
    assert scan_secrets.main([str(bad)]) == 1
    findings = scan_secrets.scan_paths([bad])
    assert findings and findings[0]["rule"] == "discord_token"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_secret_scan.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'tools.scan_secrets'`

- [ ] **Step 3: Implement `tools/scan_secrets.py`**

Rules: `discord_token` = `re.compile(r"[MN][A-Za-z\d]{23}\.[\w-]{6}\.[\w-]{27}")`; `bearer_token` = `re.compile(r"Bearer\s+[A-Za-z0-9._~+/-]{20,}=*", re.IGNORECASE)`. Skip directories `.git`, `__pycache__`, `.pytest_cache`, `bridge`, `logs`, `history`, `characters`; skip file basenames `.env.example`; skip binary files (decode errors). `main` defaults to scanning `.`, prints one line per finding (`path:line rule`), returns 1 if any finding else 0.

Also create `.github/workflows/secret-scan.yml` with `gitleaks` on `push`/`pull_request` plus a `pip-audit -r requirements.txt` step, and add a bullet under `SECURITY.md` → "Hardening Default (Sudah Diterapkan)" documenting `python -m tools.scan_secrets` and the workflow.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_secret_scan.py -q`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```bash
git add tools/scan_secrets.py tests/test_secret_scan.py .github/workflows/secret-scan.yml SECURITY.md
git commit -m "add secret scanning tool and CI workflow"
```

---

### Task 2: §3.3 Character template generator

**Files:**
- Create: `tools/gen_character.py`
- Test: `tests/test_gen_character.py`

**Interfaces:**
- Produces: `ARCHETYPES: dict[str, dict[str, str]]` (keys `tsundere`, `yandere`, `kuudere`, `dandere`; each `{"label": ..., "prompt": ...}` containing `{{char}}`/`{{user}}`), `sanitize_name(name: str) -> str`, `generate_character(name: str, archetype: str, *, base_dir: Path | None = None, force: bool = False) -> dict[str, Any]` (keys `char_id`, `overlay_path`, `trigger_path`, `overlay_status`, `trigger_status`), `main(argv: list[str] | None = None) -> int`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_gen_character.py
import pytest
from tools.gen_character import generate_character, sanitize_name


def test_generate_character_membuat_overlay_dan_trigger(tmp_path):
    result = generate_character("Rena Oomiya", "tsundere", base_dir=tmp_path)
    overlay = tmp_path / "behaviour" / "CharacterPrompt" / "Rena Oomiya.txt"
    trigger = tmp_path / "behaviour" / "Trigger.txt"
    assert overlay.exists()
    content = overlay.read_text(encoding="utf-8")
    assert "{{char}}" in content and "tsundere" in content.lower()
    assert "Rena Oomiya =" in trigger.read_text(encoding="utf-8")
    assert result["overlay_status"] == "created"


def test_generate_character_idempoten_tanpa_force(tmp_path):
    generate_character("Rena Oomiya", "tsundere", base_dir=tmp_path)
    overlay = tmp_path / "behaviour" / "CharacterPrompt" / "Rena Oomiya.txt"
    overlay.write_text("isi lama", encoding="utf-8")
    result = generate_character("Rena Oomiya", "tsundere", base_dir=tmp_path)
    assert overlay.read_text(encoding="utf-8") == "isi lama"
    assert result["overlay_status"] == "skipped"
    generate_character("Rena Oomiya", "tsundere", base_dir=tmp_path, force=True)
    assert overlay.read_text(encoding="utf-8") != "isi lama"


def test_sanitize_name_dan_archetype_invalid(tmp_path):
    assert sanitize_name("../../Rena: Oomiya?") == "Rena Oomiya"
    with pytest.raises(ValueError):
        generate_character("Rena", "tidak_ada", base_dir=tmp_path)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_gen_character.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'tools.gen_character'`

- [ ] **Step 3: Implement `tools/gen_character.py`**

`sanitize_name`: strip chars `<>:"/\|?*` and control chars, collapse whitespace, strip `" ."`; raise `ValueError` if empty. `generate_character`: validate archetype, write `behaviour/CharacterPrompt/<safe>.txt` (skip if exists unless `force`) containing the archetype prompt, and append `f"{safe} = {safe.lower()}\n"` to `behaviour/Trigger.txt` when no non-comment line already starts with `f"{safe} ="` (case-insensitive). `main`: argparse `--name`, `--archetype` (choices from `ARCHETYPES`), `--force`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_gen_character.py -q`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```bash
git add tools/gen_character.py tests/test_gen_character.py
git commit -m "add character template generator"
```

---

### Task 3: §3.1 Prompt Playground

**Files:**
- Create: `tools/prompt_playground.py`
- Test: `tests/test_prompt_playground.py`

**Interfaces:**
- Produces: `build_prompt_bundle(*, char_id: str, char_name: str, user_name: str, user_persona: str, state: dict[str, Any], context_text: str = "", extra_instruction: str = "") -> dict[str, str]` (keys `global_prompt`, `overlay`, `effective_prompt`, `roleplay_context`, `continuity_warning`, `dialogue_instruction`, `final_instruction`, `context`), `load_state(char_id: str, *, history_dir: Path | None = None) -> dict[str, Any]`, `resolve_character(char: str, *, characters_dir: Path | None = None) -> dict[str, str]`, `_create_bridge() -> PerchanceBridgeClient`, `main(argv: list[str] | None = None) -> int`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_prompt_playground.py
from core.cache import FileCache
import core.prompts as prompts
from tools import prompt_playground


def test_build_prompt_bundle_urutan_dan_override(tmp_path, monkeypatch):
    overlay_dir = tmp_path / "CharacterPrompt"
    overlay_dir.mkdir()
    (overlay_dir / "seika.txt").write_text(
        "Sifat {{char}} ke {{user}}.", encoding="utf-8"
    )
    monkeypatch.setattr(prompts, "CHARACTER_PROMPT_DIR", overlay_dir)
    monkeypatch.setattr(prompts, "_cache", FileCache())
    state = {
        "affinity": 30,
        "energy": 80,
        "mood": "Senang",
        "world_state": {"location": "Kafe", "time_of_day": "malam", "atmosphere": "hangat"},
        "outfit": "seragam",
        "mode": "lembut",
    }
    bundle = prompt_playground.build_prompt_bundle(
        char_id="seika",
        char_name="Seika",
        user_name="Ayu",
        user_persona="ramah",
        state=state,
        context_text="konteks tambahan",
        extra_instruction="mode khusus",
    )
    final = bundle["final_instruction"]
    assert final.startswith("mode khusus")
    assert final.index("Sifat Seika ke Ayu.") < final.index("Lokasi: Kafe")
    assert "konteks tambahan" in final
    assert "Seika" in bundle["effective_prompt"]


def test_dry_run_tidak_memanggil_bridge(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(prompt_playground, "CHARACTERS_DIR", tmp_path / "characters")
    monkeypatch.setattr(prompt_playground, "HISTORY_DIR", tmp_path / "history")

    def boom():
        raise AssertionError("bridge tidak boleh dibuat saat dry-run")

    monkeypatch.setattr(prompt_playground, "_create_bridge", boom)
    assert prompt_playground.main(["--char", "Seika", "--dry-run"]) == 0
    assert "Seika" in capsys.readouterr().out
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_prompt_playground.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'tools.prompt_playground'`

- [ ] **Step 3: Implement `tools/prompt_playground.py`**

Reuse `core.prompts` (`load_global_system_prompt`, `load_character_prompt`, `merge_character_prompt`), `core.rpg_state.build_roleplay_context`, `core.continuity.check_scene_continuity`, `core.runtime_settings.dialogue_length_instruction`, `core.vn_choices.VN_INSTRUCTION`, and `core.config` dirs. `final_instruction` parts order: `extra_instruction`, `dialogue_instruction`, `overlay.text`, `continuity_warning`, `roleplay_context`, `context_text` (filter empty, join `\n\n`). `main`: argparse `--char` (required), `--context` (file path), `--dry-run`, `--send`, `--yes`, `--user-name`, `--user-persona`; default/dry-run prints rendered bundle without creating a bridge; `--send` confirms unless `--yes`, then builds bridge via `_create_bridge()`, creates `CharacterSession`, and generates.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_prompt_playground.py -q`
Expected: PASS (2 passed)

- [ ] **Step 5: Commit**

```bash
git add tools/prompt_playground.py tests/test_prompt_playground.py
git commit -m "add prompt playground CLI"
```

---

### Task 4: §1.1 Topic-based memory summarization

**Files:**
- Create: `core/memory.py`
- Modify: `core/session.py` (`summarize_memory`, add `memory_context`)
- Modify: `core/bot.py` (include memory context in `kirim_dan_balas` extra parts)
- Modify: `commands/session_commands.py` (`!profile` shows topic count)
- Test: `tests/test_memory.py`

**Interfaces:**
- Produces: `core.memory.TopicMemory(name: str, content: str)`, `parse_topics(memory_text: str) -> tuple[list[TopicMemory], str]`, `format_topics(topics: list[TopicMemory], legacy: str = "") -> str`, `memory_topic_count(memory_text: str) -> int`, `format_memory_context(memory_text: str, *, max_chars: int = MAX_MEMORY_CHARS) -> str`, `summarize_memory_text(raw: str, *, max_chars: int = MAX_MEMORY_CHARS) -> str`, `merge_topic_updates(existing_text: str, updates: list[tuple[str, str]], *, max_chars: int = MAX_MEMORY_CHARS) -> str`.
- `CharacterSession.summarize_memory()` returns normalized text and saves back via `bridge.simpan_memori` when changed; `CharacterSession.memory_context()` returns `format_memory_context(await self.memory())`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_memory.py
from types import SimpleNamespace
from commands.session_commands import handle_profile
from core import memory


def test_parse_dan_format_topik_backward_compatible():
    raw = "Memori lama tanpa topik."
    topics, legacy = memory.parse_topics(raw)
    assert topics == [] and legacy == raw
    text = memory.format_topics([memory.TopicMemory("Kafe", "Seika suka teh.")])
    assert "[TOPIC: Kafe]" in text and "[/TOPIC]" in text
    assert memory.memory_topic_count(text) == 1


def test_summarize_memory_text_membatasi_dan_idempoten():
    raw = "Fakta penting. " * 2000
    result = memory.summarize_memory_text(raw, max_chars=600)
    assert len(result) <= 600
    assert "[TOPIC:" in result
    assert memory.summarize_memory_text(result, max_chars=600) == result


def test_merge_topic_updates_idempoten():
    base = memory.format_topics([memory.TopicMemory("Kafe", "Seika suka teh.")])
    once = memory.merge_topic_updates(base, [("Kafe", "Seika suka teh.")], max_chars=600)
    twice = memory.merge_topic_updates(once, [("Kafe", "Seika suka teh.")], max_chars=600)
    assert once == twice
    assert "Seika suka teh." in once


def test_format_memory_context_kosong_dan_isi():
    assert memory.format_memory_context("") == ""
    ctx = memory.format_memory_context(
        memory.format_topics([memory.TopicMemory("Kafe", "Seika suka teh.")])
    )
    assert "[MEMORI JANGKA PANJANG]" in ctx and "Kafe" in ctx


class _Msg:
    def __init__(self):
        self.replies = []

    async def reply(self, content=None, **kwargs):
        self.replies.append((content, kwargs))
        return SimpleNamespace(id=1)


async def test_profile_menampilkan_jumlah_topik(tmp_path):
    png = tmp_path / "char.png"
    png.write_bytes(b"x")
    topic_text = "[TOPIC: Kafe]\nSeika suka teh.\n[/TOPIC]"

    class _Session:
        state = {}
        mood = "Netral"

        async def memory(self):
            return topic_text

    bot = SimpleNamespace(
        card={"name": "Seika", "description": "d", "lorebook": []},
        trigger_names=[],
        session=_Session(),
        png_path=str(png),
    )
    msg = _Msg()
    await handle_profile(bot, msg, "Ayu")
    embed = msg.replies[-1][1]["embed"]
    field = next(f for f in embed.fields if f.name == "Memori AI")
    assert "1 topik" in field.value
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_memory.py -q`
Expected: FAIL with `ImportError: cannot import name 'memory' from 'core'`

- [ ] **Step 3: Implement `core/memory.py` and wire it**

`TOPIC_PATTERN = re.compile(r"\[TOPIC:\s*(?P<name>[^\]]+?)\]\s*(?P<body>.*?)\s*\[/TOPIC\]", re.S)`. Unmatched text is `legacy`. `format_memory_context` emits `[MEMORI JANGKA PANJANG]\n...` truncated to `max_chars` (return `""` if empty). `summarize_memory_text`: parse, fold legacy into topic `"Umum"`, compress over-budget topic bodies (keep names, trim longest) until `<= max_chars`, format. `merge_topic_updates`: normalize existing, case-insensitive topic merge, skip content already present (idempotent), enforce budget. In `core/session.py` `summarize_memory` normalize+save; add `memory_context`. In `core/bot.py` `kirim_dan_balas`, append `await self.session.memory_context()` (if callable) to `extra_parts`. In `commands/session_commands.py`, add topic count to the "Memori AI" field value (`f"{count} topik · ..."` when count > 0).

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_memory.py tests/test_session.py tests/test_rpg_state.py -q`
Expected: PASS (all)

- [ ] **Step 5: Commit**

```bash
git add core/memory.py core/session.py core/bot.py commands/session_commands.py tests/test_memory.py
git commit -m "add topic-based memory summarization"
```

---

### Task 5: §1.2 Emotional State Machine

**Files:**
- Create: `core/emotion.py`
- Modify: `core/config.py` (add `EMOTION_*` env)
- Modify: `core/rpg_state.py` (delegate `apply_*_effects` to `emotion.apply_event`)
- Modify: `core/session.py` (use `apply_event` in `apply_action`/`apply_turn`/`apply_sleep`)
- Modify: `.env.example`, `README.md`
- Test: `tests/test_emotion.py`

**Interfaces:**
- Produces: `core.emotion.EmotionEvent(kind: str, value: str = "", other_names: tuple[str, ...] = (), decay: int = 0)`; `apply_event(state: Any, event: EmotionEvent) -> dict[str, Any]`; `is_proactive_ready(state: Any, *, threshold: int | None = None) -> bool`. Kinds: `"action"` (value = canonical command), `"turn"`, `"sleep"`. Config: `EMOTION_JEALOUSY_DECAY_PER_TURN` (default 2), `EMOTION_TRUST_DECAY_PER_TURN` (default 0), `EMOTION_PROACTIVE_THRESHOLD` (default 70).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_emotion.py
from core.emotion import EmotionEvent, apply_event, is_proactive_ready
from core.rpg_state import default_gameplay_state


def test_transisi_aksi_dan_prioritas_energi():
    state = default_gameplay_state()
    state["energy"] = 50
    gift = apply_event(state, EmotionEvent("action", value="!give"))
    assert gift["mood"] == "Senang" and gift["affinity"] == 5
    state.update(gift)
    state["energy"] = 10
    tired = apply_event(state, EmotionEvent("action", value="!kiss"))
    assert tired["mood"] == "Ngantuk"


def test_decay_cemburu_saat_tanpa_mention():
    state = default_gameplay_state()
    state["jealousy"] = 20
    result = apply_event(state, EmotionEvent("turn", decay=2))
    assert result["jealousy"] == 18
    mention = apply_event(state, EmotionEvent("turn", other_names=("Yumenoki",), decay=2))
    assert mention["jealousy"] == 35 and mention["mood"] == "Kesal"


def test_nilai_di_luar_rentang_di_clamp():
    state = default_gameplay_state()
    state["energy"] = 99
    result = apply_event(state, EmotionEvent("action", value="!massage"))
    assert 0 <= result["energy"] <= 100


def test_is_proactive_ready():
    state = default_gameplay_state()
    assert is_proactive_ready(state, threshold=0) is True
    state["energy"] = 0
    assert is_proactive_ready(state, threshold=0) is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_emotion.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'core.emotion'`

- [ ] **Step 3: Implement `core/emotion.py` and delegate**

`emotion.py` imports the delta/constant tables from `core.rpg_state` at module top. `apply_event`: `"action"` uses action deltas and `ACTION_MOODS`; `"turn"` subtracts energy `decay`, adds `MENTION_JEALOUSY_DELTA` / subtracts `MENTION_TRUST_DELTA` + `mood="Kesal"` when `other_names` present, otherwise decays jealousy by `EMOTION_JEALOUSY_DECAY_PER_TURN` and trust by `EMOTION_TRUST_DECAY_PER_TURN`; `"sleep"` restores energy and sets morning world state; low energy (`<= ENERGY_LOW_THRESHOLD`) always forces `"Ngantuk"`. In `core/rpg_state.py`, keep existing signatures and delegate with a local `from core.emotion import ...` inside each function (avoids circular import). In `core/session.py`, route `apply_action`/`apply_turn`/`apply_sleep` through `apply_event`. Add the three env vars to `core/config.py`, `.env.example`, and `README.md` table.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_emotion.py tests/test_rpg_state.py -q`
Expected: PASS (all)

- [ ] **Step 5: Commit**

```bash
git add core/emotion.py core/config.py core/rpg_state.py core/session.py .env.example README.md tests/test_emotion.py
git commit -m "add explicit emotional state machine"
```

---

### Task 6: §2.1 Bridge connection pool

**Files:**
- Modify: `core/config.py` (add `BRIDGE_MAX_CONNECTIONS`, `BRIDGE_MAX_KEEPALIVE`)
- Modify: `core/bridge_client.py` (pass `httpx.Limits`)
- Modify: `.env.example`, `README.md`
- Test: `tests/test_bridge_client.py` (append test)

**Interfaces:**
- Produces: `PerchanceBridgeClient(..., max_connections: Optional[int] = None, max_keepalive: Optional[int] = None)`; limits stored in `self._limits` and applied to `self.client` via `httpx.Limits`.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_bridge_client.py`:

```python
async def test_connection_pool_limits_dan_tutup():
    client = PerchanceBridgeClient("http://bridge.test", max_connections=7, max_keepalive=3)
    pool = client.client._transport._pool
    assert pool._max_connections == 7
    assert pool._max_keepalive_connections == 3
    await client.tutup()
    assert client.client.is_closed
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_bridge_client.py::test_connection_pool_limits_dan_tutup -q`
Expected: FAIL with `TypeError: ... unexpected keyword argument 'max_connections'`

- [ ] **Step 3: Implement limits**

Add config defaults `BRIDGE_MAX_CONNECTIONS=20`, `BRIDGE_MAX_KEEPALIVE=10`. In `__init__`, resolve args from params or config, build `self._limits = httpx.Limits(max_connections=..., max_keepalive_connections=..., keepalive_expiry=30.0)` and pass `limits=self._limits` into `httpx.AsyncClient(...)`. Document the env vars in `.env.example` and `README.md`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_bridge_client.py -q`
Expected: PASS (all)

- [ ] **Step 5: Commit**

```bash
git add core/config.py core/bridge_client.py .env.example README.md tests/test_bridge_client.py
git commit -m "add configurable bridge connection pool limits"
```

---

### Task 7: §2.2 Client-side streaming cancellation

**Files:**
- Modify: `core/bridge_client.py`
- Modify: `core/bot.py`
- Modify: `commands/replies.py`
- Modify: `ui/views.py`
- Test: `tests/test_stream_cancel.py`

**Interfaces:**
- Produces: `GenerationCancelled(RuntimeError)`; `GenerationToken` with `cancel()` and `cancelled: bool`; `PerchanceBridgeClient.begin_generation(chat_id: str) -> GenerationToken`, `cancel_active(chat_id: str) -> bool`, `end_generation(chat_id: str, token: GenerationToken) -> None`; `generate_balasan_stream(..., token: Optional[GenerationToken] = None)` and `generate_balasan(..., token: Optional[GenerationToken] = None)` raise `GenerationCancelled` and never retry once cancelled.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_stream_cancel.py
import asyncio

import httpx
import pytest

import commands.replies as replies
from core.bridge_client import GenerationCancelled, PerchanceBridgeClient


def _sse_transport(events, on_request=None):
    def handler(request):
        if on_request:
            on_request(request)
        body = "".join(f"data: {e}\n\n" for e in events)
        return httpx.Response(
            200, text=body, headers={"content-type": "text/event-stream"}, request=request
        )

    return httpx.MockTransport(handler)


async def test_cancel_di_tengah_token():
    events = [
        '{"type":"token","text":"Hal"}',
        '{"type":"token","text":"o"}',
        '{"type":"done","messages":[{"content":"Halo"}]}',
    ]
    bridge = PerchanceBridgeClient("http://bridge.test", transport=_sse_transport(events))
    token = bridge.begin_generation("chat_1")
    seen = []

    async def on_token(text):
        seen.append(text)
        token.cancel()

    with pytest.raises(GenerationCancelled):
        await bridge.generate_balasan_stream(
            "chat_1", "Seika", on_token=on_token, token=token
        )
    assert seen == ["Hal"]
    bridge.end_generation("chat_1", token)


async def test_cancel_sebelum_token_pertama_dan_cancel_active():
    called = []
    bridge = PerchanceBridgeClient(
        "http://bridge.test",
        transport=_sse_transport([], on_request=lambda r: called.append(r)),
    )
    token = bridge.begin_generation("chat_1")
    assert bridge.cancel_active("chat_1") is True
    with pytest.raises(GenerationCancelled):
        await bridge.generate_balasan_stream("chat_1", "Seika", token=token)
    assert called == []


async def test_regenerate_command_cancel_sebelum_lock(monkeypatch):
    calls = []
    edited = []

    async def fake_edit(bot, message, teks, **kw):
        edited.append(teks)

    monkeypatch.setattr(replies, "_edit_atau_kirim", fake_edit)

    class _Bridge:
        def cancel_active(self, chat_id):
            calls.append(("cancel", chat_id))
            return True

    class _Session:
        chat_id = "chat_1"

        async def regenerate_last(self, user, persona):
            calls.append(("regen",))
            return "baru"

    class _Lock:
        async def __aenter__(self):
            calls.append(("lock",))
            return self

        async def __aexit__(self, *a):
            return False

    class _Bot:
        bridge = _Bridge()
        session = _Session()
        turn_lock = _Lock()

    class _Msg:
        channel = object()

        async def reply(self, *a, **k):
            pass

    await replies.handle_regenerate(_Bot(), _Msg(), "Ayu", "")
    assert calls[:2] == [("cancel", "chat_1"), ("lock",)]
    assert edited == ["baru"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_stream_cancel.py -q`
Expected: FAIL with `ImportError: cannot import name 'GenerationCancelled'`

- [ ] **Step 3: Implement cancellation**

Add `GenerationCancelled`, `GenerationToken` (uses `asyncio.Event`), and the registry methods on the bridge client. In `_stream_with_retry` and `generate_balasan`: check `token.cancelled` before request, before each `on_token`, and before any retry; on cancel raise `GenerationCancelled` (exit the `async with self.client.stream(...)` so the response closes) and do not call `_find_saved_reply_after`. In `core/bot.py`, create a token around `kirim_dan_balas` generation, pass it through `_kirim_dan_generate` → `_generate_retry` → `generate_balasan_stream`, always `end_generation` in `finally`, and catch `GenerationCancelled` to clean the preview and return `None` silently. In `commands/replies.py` `handle_regenerate` and `ui/views.py` `regenerate_button`, call `bridge.cancel_active(chat_id)` before acquiring `turn_lock`; in the button, also disable the button and edit the message immediately.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_stream_cancel.py tests/test_bot_streaming.py tests/test_bot_retry.py -q`
Expected: PASS (all)

- [ ] **Step 5: Commit**

```bash
git add core/bridge_client.py core/bot.py commands/replies.py ui/views.py tests/test_stream_cancel.py
git commit -m "add client-side streaming cancellation"
```

---

### Task 8: §4.2 Backup / restore script

**Files:**
- Create: `tools/backup.py`
- Create: `tools/restore.py`
- Modify: `README.md`
- Test: `tests/test_backup_restore.py`

**Interfaces:**
- Produces: `tools.backup.create_backup(output_dir: Path, *, base_dir: Path | None = None, sources: Sequence[str] | None = None, include_env: bool = False, retention: int | None = None, dry_run: bool = False) -> Path | None`, `verify_backup(zip_path: Path) -> bool`, `main(argv=None) -> int`; `tools.restore.restore_backup(zip_path: Path, target_dir: Path, *, force: bool = False) -> None`, `main(argv=None) -> int`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_backup_restore.py
import json
import sqlite3
import zipfile

import pytest

from tools.backup import create_backup, verify_backup
from tools.restore import restore_backup


def _make_fixture(root):
    (root / "history").mkdir(parents=True)
    (root / "history" / "seika_state.json").write_text(
        '{"chat_id":"c1"}', encoding="utf-8"
    )
    db = root / "bridge" / "data" / "chat.db"
    db.parent.mkdir(parents=True)
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE t(x)")
    conn.execute("INSERT INTO t VALUES (42)")
    conn.commit()
    conn.close()


def test_backup_restore_roundtrip(tmp_path):
    src = tmp_path / "src"
    _make_fixture(src)
    archive = create_backup(tmp_path / "backups", base_dir=src)
    assert archive.exists() and verify_backup(archive) is True
    dst = tmp_path / "dst"
    dst.mkdir()
    restore_backup(archive, dst, force=True)
    assert json.loads((dst / "history" / "seika_state.json").read_text()) == {
        "chat_id": "c1"
    }
    conn = sqlite3.connect(dst / "bridge" / "data" / "chat.db")
    assert conn.execute("SELECT x FROM t").fetchone() == (42,)
    conn.close()


def test_checksum_korup_terdeteksi(tmp_path):
    src = tmp_path / "src"
    _make_fixture(src)
    archive = create_backup(tmp_path / "b", base_dir=src)
    broken = tmp_path / "broken.zip"
    with zipfile.ZipFile(archive) as zin, zipfile.ZipFile(broken, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename.endswith("seika_state.json"):
                data = b"tampered"
            zout.writestr(item, data)
    assert verify_backup(broken) is False
    with pytest.raises(ValueError):
        restore_backup(broken, tmp_path / "dst", force=True)


def test_dry_run_dan_retention(tmp_path):
    src = tmp_path / "src"
    _make_fixture(src)
    out = tmp_path / "b"
    assert create_backup(out, base_dir=src, dry_run=True) is None
    assert not out.exists()
    for _ in range(3):
        create_backup(out, base_dir=src)
    create_backup(out, base_dir=src, retention=2)
    assert len(list(out.glob("backup-*.zip"))) == 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_backup_restore.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'tools.backup'`

- [ ] **Step 3: Implement backup/restore**

Default sources: `history`, `characters`, `behaviour`, `bridge/data` (skip missing), plus `.env` only with `include_env`. Copy SQLite files (`*.db`, `*.sqlite`, `*.sqlite3`) via `sqlite3.Connection.backup()` into a temp file before adding to the zip. Archive name `backup-YYYYMMDD-HHMMSS-<uuid6>.zip`; include `manifest.json` with `{"version": 1, "created_at": ..., "files": {arcname: sha256}}`. `verify_backup` re-hashes every file and returns `False` on mismatch/missing manifest. `restore_backup` verifies first (raise `ValueError` if invalid), refuses non-empty target without `force=True`, extracts to a temp dir, then atomically replaces each top-level item (with rollback on failure). `retention` keeps the newest N archives. Document usage in `README.md`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_backup_restore.py -q`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```bash
git add tools/backup.py tools/restore.py README.md tests/test_backup_restore.py
git commit -m "add backup and restore tools"
```

---

### Task 9: §3.2 Regression / golden-master suite

**Files:**
- Create: `tools/golden.py`
- Create: `tests/golden/basic/case.json`
- Create: `tests/golden/basic/expected.txt`
- Test: `tests/test_golden.py`

**Interfaces:**
- Produces: `tools.golden.run_case(case_path: Path, expected_path: Path) -> tuple[bool, str]`, `live_enabled() -> bool`, `render_case(case_path: Path) -> str`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_golden.py
from pathlib import Path

from tools.golden import live_enabled, run_case

GOLDEN = Path("tests/golden/basic")


def test_golden_basic_lulus():
    ok, diff = run_case(GOLDEN / "case.json", GOLDEN / "expected.txt")
    assert ok, diff


def test_golden_mendeteksi_perubahan_satu_kata(tmp_path):
    expected = tmp_path / "expected.txt"
    text = (GOLDEN / "expected.txt").read_text(encoding="utf-8")
    expected.write_text(text.replace("Kafe", "Pantai", 1), encoding="utf-8")
    ok, diff = run_case(GOLDEN / "case.json", expected)
    assert not ok and "Pantai" in diff


def test_golden_live_skip_tanpa_env(monkeypatch):
    monkeypatch.delenv("RUN_LIVE_GOLDEN", raising=False)
    assert live_enabled() is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_golden.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'tools.golden'`

- [ ] **Step 3: Implement golden runner and fixture**

`tools/golden.py`: `render_case` loads `case.json` (keys `char_id`, `char_name`, `user_name`, `user_persona`, `state`, `context_text`, `extra_instruction`) and returns `prompt_playground.render_bundle(build_prompt_bundle(...))`. `run_case` compares rendered text with `expected.txt` and returns `(False, unified_diff)` on mismatch. `live_enabled` checks `RUN_LIVE_GOLDEN` in `{"1", "true", "yes"}`. Create `tests/golden/basic/case.json` with `char_id="seika"`, `char_name="Seika"`, `user_name="Ayu"`, state containing `location="Kafe"`, then generate `expected.txt` from `render_case` and verify.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_golden.py -q`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```bash
git add tools/golden.py tests/golden tests/test_golden.py
git commit -m "add offline golden-master regression suite"
```

---

### Task 10: §5 QOL — `!relationship` / `!affinity`

**Files:**
- Create: `commands/qol.py`
- Modify: `commands/router.py` (add `!relationship`, `!affinity` to `ALL_COMMANDS` and dispatch)
- Modify: `core/group.py` (add `get_bot(char_id) -> Any`)
- Modify: `ui/help.py`, `README.md`
- Test: `tests/test_qol_relationship.py`

**Interfaces:**
- Produces: `commands.qol.handle_relationship_command(bot, message, arg, user_name, user_persona) -> None`; `commands.qol.SPECIAL_SCENES: dict[str, str]`; `RPGroupCoordinator.get_bot(char_id: str) -> Any`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_qol_relationship.py
from types import SimpleNamespace

from commands.qol import handle_relationship_command
from core.rpg_state import clamp_affinity, default_gameplay_state


class _Session:
    def __init__(self):
        self.state = default_gameplay_state()

    @property
    def affinity(self):
        return self.state["affinity"]

    def adjust_affinity(self, delta):
        self.state["affinity"] = clamp_affinity(self.state["affinity"] + delta)
        return self.state["affinity"]


class _Msg:
    def __init__(self):
        self.replies = []

    async def reply(self, content=None, **kwargs):
        self.replies.append((content, kwargs))
        return SimpleNamespace(id=1)


async def test_relationship_lihat_dan_ubah_affinity():
    bot = SimpleNamespace(card={"name": "Seika"}, session=_Session(), trigger_names=["Seika"])
    msg = _Msg()
    await handle_relationship_command(bot, msg, "", "Ayu", "")
    assert "affinity" in msg.replies[-1][0].lower()
    await handle_relationship_command(bot, msg, "+10", "Ayu", "")
    assert bot.session.state["affinity"] == 10
    assert "10" in msg.replies[-1][0]


async def test_relationship_membuka_scene_khusus_saat_dekat():
    bot = SimpleNamespace(card={"name": "Seika"}, session=_Session(), trigger_names=["Seika"])
    bot.session.state["affinity"] = 55
    msg = _Msg()
    await handle_relationship_command(bot, msg, "+10", "Ayu", "")
    assert bot.session.state["affinity"] == 65
    assert "Dekat" in msg.replies[-1][0]
    assert "Scene khusus" in msg.replies[-1][0]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_qol_relationship.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'commands.qol'`

- [ ] **Step 3: Implement relationship command**

`handle_relationship_command`: empty arg → show `format_affinity`, milestone hint, and a matrix of registered characters (via `group.registered_characters()` + `group.get_bot(char_id).session.affinity` when available); `+N`/`-N` → `session.adjust_affinity`; numeric arg → set via difference; on crossing into label `"Dekat"` append `SPECIAL_SCENES["Dekat"]` ("Scene khusus terbuka: ..."). Add `get_bot` to `RPGroupCoordinator`. Register `!relationship`/`!affinity` in `commands/router.py` (`ALL_COMMANDS`, responder-only branch) and document in `ui/help.py` + `README.md`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_qol_relationship.py -q`
Expected: PASS (2 passed)

- [ ] **Step 5: Commit**

```bash
git add commands/qol.py commands/router.py core/group.py ui/help.py README.md tests/test_qol_relationship.py
git commit -m "add relationship and affinity command"
```

---

### Task 11: §5 QOL — `!schedule` / `!calendar`

**Files:**
- Create: `core/schedule.py`
- Modify: `commands/qol.py` (add `handle_schedule_command`)
- Modify: `commands/router.py` (add `!schedule`, `!calendar`)
- Modify: `ui/help.py`, `README.md`
- Test: `tests/test_qol_schedule.py`

**Interfaces:**
- Produces: `core.schedule.ScheduleEvent(title: str, time_of_day: str = "", location: str = "", atmosphere: str = "", recurring: str = "")`, `list_events(state: dict) -> list[ScheduleEvent]`, `add_event(state: dict, event: ScheduleEvent) -> list[ScheduleEvent]`, `apply_event_to_world(state: dict, event: ScheduleEvent) -> dict[str, str]`; `commands.qol.handle_schedule_command(bot, message, arg, user_name, user_persona) -> None`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_qol_schedule.py
from types import SimpleNamespace

from commands.qol import handle_schedule_command
from core.schedule import list_events


class _Session:
    def __init__(self):
        self.state = {
            "world_state": {"location": "", "time_of_day": "", "atmosphere": ""},
            "schedule": [],
        }

    def set_world_state(self, **fields):
        self.state["world_state"].update(
            {k: v for k, v in fields.items() if v is not None}
        )
        return self.state["world_state"]


class _Msg:
    def __init__(self):
        self.replies = []

    async def reply(self, content=None, **kwargs):
        self.replies.append((content, kwargs))
        return SimpleNamespace(id=1)


async def test_schedule_add_list_apply():
    session = _Session()
    msg = _Msg()
    bot = SimpleNamespace(card={"name": "Seika"}, session=session, trigger_names=["Seika"])
    await handle_schedule_command(
        bot, msg, "add Festival Sekolah | sore | halaman sekolah", "Ayu", ""
    )
    events = list_events(session.state)
    assert events and events[0].title == "Festival Sekolah"
    await handle_schedule_command(bot, msg, "list", "Ayu", "")
    assert "Festival Sekolah" in msg.replies[-1][0]
    await handle_schedule_command(bot, msg, "apply 1", "Ayu", "")
    assert session.state["world_state"]["location"] == "halaman sekolah"
    assert session.state["world_state"]["time_of_day"] == "sore"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_qol_schedule.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'core.schedule'`

- [ ] **Step 3: Implement schedule**

`core/schedule.py` stores events as dicts under `state["schedule"]`; normalize/validate lengths; `add_event` dedupes by `(title.lower(), time_of_day.lower())`; `apply_event_to_world` returns non-empty `location`/`time_of_day`/`atmosphere`. `handle_schedule_command`: `add <title> | <time> | <location> | <atmosphere>` (only title required), `list` (or empty), `apply <1-based index>` (calls `session.set_world_state(**fields)`), `remove <index>`. Register `!schedule` and `!calendar` (same handler) in router; update help + README.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_qol_schedule.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add core/schedule.py commands/qol.py commands/router.py ui/help.py README.md tests/test_qol_schedule.py
git commit -m "add schedule and calendar commands"
```

---

### Task 12: §5 QOL — `!lang id/en/jp`

**Files:**
- Modify: `core/runtime_settings.py` (language setting + instruction)
- Modify: `core/prompts.py` (dynamic default language rule)
- Modify: `core/bot.py`, `core/session.py`, `tools/prompt_playground.py` (inject language instruction)
- Modify: `commands/qol.py`, `commands/router.py`, `ui/help.py`, `README.md`
- Test: `tests/test_qol_lang.py`

**Interfaces:**
- Produces: `core.runtime_settings.LANGUAGES = ("id", "en", "jp")`, `normalize_language(value, default="id") -> str`, `get_language() -> str`, `set_language(value) -> str`, `language_instruction(value=None) -> str`; `commands.qol.handle_lang_command(bot, message, arg, user_name, user_persona) -> None`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_qol_lang.py
from types import SimpleNamespace

import core.runtime_settings as rs
from commands.qol import handle_lang_command


class _Msg:
    def __init__(self):
        self.replies = []

    async def reply(self, content=None, **kwargs):
        self.replies.append((content, kwargs))
        return SimpleNamespace(id=1)


def test_normalize_language():
    assert rs.normalize_language("EN") == "en"
    assert rs.normalize_language("jp") == "jp"
    assert rs.normalize_language("xx") == "id"


async def test_lang_command_mengubah_setting(tmp_path, monkeypatch):
    monkeypatch.setattr(rs, "SETTINGS_PATH", tmp_path / "runtime_settings.json")
    msg = _Msg()
    bot = SimpleNamespace(card={"name": "Seika"}, session=object(), trigger_names=["Seika"])
    await handle_lang_command(bot, msg, "en", "Ayu", "")
    assert rs.get_language() == "en"
    assert "English" in rs.language_instruction()
    await handle_lang_command(bot, msg, "id", "Ayu", "")
    assert rs.get_language() == "id"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_qol_lang.py -q`
Expected: FAIL with `AttributeError: module 'core.runtime_settings' has no attribute 'normalize_language'`

- [ ] **Step 3: Implement language toggle**

Add `LANGUAGE_INSTRUCTIONS` for `id`/`en`/`jp` (explicit instruction to respond in that language), store under settings key `"language"`, default `"id"`. `handle_lang_command`: empty arg shows current language; `id`/`en`/`jp` (aliases `indonesia`, `english`, `japanese`) calls `set_language` and replies. Inject `language_instruction()` into `_gabung_extra` (session), `kirim_dan_balas` extra parts (bot), and `build_prompt_bundle` (playground). In `core/prompts.py`, replace the hardcoded `[Language Rules - CRITICAL]` bullet in `DEFAULT_GLOBAL_SYSTEM_PROMPT` with `{{language_rules}}` and substitute `language_instruction()` in `load_global_system_prompt` (local import to avoid cycles). Register `!lang` in router (`GLOBAL_COMMANDS`), update help + README.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_qol_lang.py tests/test_prompts.py -q`
Expected: PASS (all)

- [ ] **Step 5: Commit**

```bash
git add core/runtime_settings.py core/prompts.py core/bot.py core/session.py tools/prompt_playground.py commands/qol.py commands/router.py ui/help.py README.md tests/test_qol_lang.py
git commit -m "add runtime language toggle"
```

---

### Task 13: Update roadmap and final verification

**Files:**
- Modify: `docs/roadmap.md`
- Modify: `README.md` (new commands/config/features summary)
- Test: full suite

- [ ] **Step 1: Update `docs/roadmap.md`**

Remove all completed items (§1.1, §1.2, §2.1, §2.2, §3.1, §3.2, §3.3, §4.1, §4.2, §5 rows) and add an archive line naming the commits; keep the DoD section with the updated baseline test count. Update `README.md` sections for the new commands (`!relationship`/`!affinity`, `!schedule`/`!calendar`, `!lang`), tools (`scan_secrets`, `gen_character`, `prompt_playground`, `backup`/`restore`), env vars, and memory/emotion behavior.

- [ ] **Step 2: Run full verification**

Run: `python -m pytest -q`
Expected: PASS (all, count >= 231 + new tests)

Run: `python -m tools.scan_secrets .`
Expected: exit 0 (no findings)

Run: `python -m py_compile core/memory.py core/emotion.py core/schedule.py tools/scan_secrets.py tools/gen_character.py tools/prompt_playground.py tools/backup.py tools/restore.py tools/golden.py commands/qol.py`
Expected: exit 0

- [ ] **Step 3: Commit**

```bash
git add docs/roadmap.md README.md
git commit -m "update roadmap and docs after roadmap implementation"
```
