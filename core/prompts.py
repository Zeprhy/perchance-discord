from __future__ import annotations

import os
from pathlib import Path

from core.cache import FileCache
from core.config import BEHAVIOUR_DIR

GLOBAL_PROMPT_PATH = BEHAVIOUR_DIR / "GlobalSystemPrompt.txt"
USER_PERSONA_PATH = BEHAVIOUR_DIR / "UserPersona.txt"
TRIGGER_PATH = BEHAVIOUR_DIR / "Trigger.txt"

_cache = FileCache()


def replace_placeholders(teks: str, char_name: str = "", user_name: str = "") -> str:
    if char_name:
        teks = teks.replace("{{char}}", char_name).replace("{{Char}}", char_name)
    if user_name:
        teks = teks.replace("{{user}}", user_name).replace("{{User}}", user_name)
    return teks


def load_global_system_prompt(char_name: str = "", user_name: str = "") -> str:
    content = _cache.read_text(GLOBAL_PROMPT_PATH).strip()
    if not content:
        return ""
    return replace_placeholders(content, char_name=char_name, user_name=user_name)


def merge_rules(base_rules: list[str] | None, global_prompt: str) -> list[str]:
    rules = list(base_rules) if base_rules else []
    if global_prompt:
        rules.append(global_prompt)
    return rules


def load_user_persona(default_name: str = "User", default_desc: str = "") -> tuple[str, str]:
    raw = _cache.read_text(USER_PERSONA_PATH)
    if not raw.strip():
        return default_name, default_desc

    name = default_name
    desc_lines: list[str] = []
    mode: str | None = None

    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue

        lower = stripped.lower()
        if lower.startswith("name:") or lower.startswith("nama:"):
            val = stripped.split(":", 1)[1].strip()
            if val:
                name = val
            mode = "name"
        elif lower.startswith("description:") or lower.startswith("deskripsi:"):
            val = stripped.split(":", 1)[1].strip()
            if val:
                desc_lines.append(val)
            mode = "desc"
        elif mode == "desc":
            desc_lines.append(line.rstrip())

    description = "\n".join(desc_lines).strip() or default_desc
    return name, description


def save_user_persona(name: str, description: str) -> None:
    BEHAVIOUR_DIR.mkdir(parents=True, exist_ok=True)
    text = f"Name: {name.strip()}\nDescription: {description.strip()}\n"
    tmp_path = USER_PERSONA_PATH.with_name(USER_PERSONA_PATH.name + ".tmp")
    tmp_path.write_text(text, encoding="utf-8")
    os.replace(tmp_path, USER_PERSONA_PATH)
    _cache.clear()


def _iter_trigger_lines(raw: str):
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" in stripped:
            key, values = stripped.split("=", 1)
            yield key.strip(), values
        else:
            yield "*", stripped


def load_triggers_for_character(char_id: str, char_name: str) -> list[str]:
    raw = _cache.read_text(TRIGGER_PATH)
    if not raw.strip():
        return []

    targets = {char_id.strip().lower(), char_name.strip().lower()}
    triggers: list[str] = []

    for key, values in _iter_trigger_lines(raw):
        if key.lower() in targets or key == "*":
            for item in values.split(","):
                trigger = item.strip()
                if trigger:
                    triggers.append(trigger)

    return list(dict.fromkeys(triggers))


def load_all_triggers() -> list[str]:
    raw = _cache.read_text(TRIGGER_PATH)
    if not raw.strip():
        return []

    triggers: list[str] = []
    for _, values in _iter_trigger_lines(raw):
        for item in values.split(","):
            trigger = item.strip()
            if trigger:
                triggers.append(trigger)
    return list(dict.fromkeys(triggers))
