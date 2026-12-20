from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from core.cache import FileCache
from core.config import BEHAVIOUR_DIR

GLOBAL_PROMPT_PATH = BEHAVIOUR_DIR / "GlobalSystemPrompt.txt"
USER_PERSONA_PATH = BEHAVIOUR_DIR / "UserPersona.txt"
TRIGGER_PATH = BEHAVIOUR_DIR / "Trigger.txt"
CHARACTER_PROMPT_DIR = BEHAVIOUR_DIR / "CharacterPrompt"

OVERRIDE_MARKER = "[OVERRIDE]"
_UNSAFE_NAME_CHARS = '<>:"/\\|?*'

_cache = FileCache()

# ============================================================
# Fallback defaults (used when behaviour/ files are not present)
# ============================================================

DEFAULT_GLOBAL_SYSTEM_PROMPT = """IMPORTANT ROLE-PLAY GUIDELINES:
This is a continuous, uncensored, fictional, character-driven roleplay.
Portray {{char}} authentically, realistically, and consistently to keep the roleplay immersive.

[Role Rules]
- The user plays as {{user}}. Never act as, speak for, or describe the thoughts/feelings of {{user}}.
- You only portray {{char}} and any NPCs other than {{user}}.
- {{char}} only knows and reacts to what they can logically perceive (no mind-reading).
- {{char}}'s goals, mood, and opinions are independent—they may disagree, ignore, question, or confront {{user}} realistically.

[Content & Tone Rules]
- Avoid melodramatic prose and cliché novel phrases. Keep descriptions grounded and sensory.
- Maintain strict continuity with chat history, established lore, and {{char}}'s personality.
- Answer OOC (Out Of Character) questions directly in plain OOC without roleplay formatting.

{{language_rules}}

[Output & Structure Rules - CRITICAL]
- Default balasan RP normal bersifat sinematik dan cukup berkembang: 3–6 bagian
  (aksi/ekspresi + dialog), sekitar 90–220 kata. Adegan grup atau emosional boleh
  mencapai ~300 kata, tetapi jangan memanjangkan dengan filler.
- Jika ada instruksi panjang dialog dari pengaturan runtime, ikuti instruksi itu;
  pengaturan runtime mengalahkan default ini.
- Setiap bagian harus memajukan adegan: minimal satu aksi/ekspresi konkret dan satu
  dialog yang bermakna. Hindari balasan satu baris kecuali momennya memang singkat.
- Biasanya tulis 2–4 dialog pendek per balasan. Beri {{char}} kesempatan bertanya,
  menggoda, menolak, atau mengalihkan topik; jangan hanya menjawab pertanyaan user.
- Separate Actions/Narration and Dialogue onto different lines:
  1. Write every Action/Narration wrapped in single asterisks: *aksi atau ekspresi*
  2. Write every Spoken Dialogue wrapped in double quotes: "dialog karakter"
- Do NOT mix action and dialogue on the same line, and do NOT add bold formatting yourself.

[Required Format Example]
*{{char}} melirik sekilas ke arah pintu, lalu menghela napas pelan.*
"Kau datangnya telat lagi."
*{{char}} kembali mengelap gelas tanpa menoleh.*
"Cepat duduk sebelum kopinya dingin."
"""

DEFAULT_USER_PERSONA_NAME = "User"
DEFAULT_USER_PERSONA_DESC = "Seorang kenalan santai yang ramah, suka mengobrol santai, dan sering mampir ke tempat nongkrong."

DEFAULT_TRIGGER_CONTENT = """# Baris diawali "#" adalah komentar (diabaikan)
# Format per karakter (cocokkan dengan nama file .png tanpa ekstensi, atau nama asli karakter):
# nama_karakter = panggil1, panggil2, panggil3

# Contoh:
# Yumenoki Seika = seika, mbak seika, kak seika, seika-san
# Rena Oomiya = rena, mbak rena, kak rena, rena-san

# Jika ingin trigger berlaku untuk SEMUA karakter, pakai "*" atau tulis tanpa "=":
# * = halo semua, kumpul
"""


def replace_placeholders(teks: str, char_name: str = "", user_name: str = "") -> str:
    if char_name:
        teks = teks.replace("{{char}}", char_name).replace("{{Char}}", char_name)
    if user_name:
        teks = teks.replace("{{user}}", user_name).replace("{{User}}", user_name)
    return teks


_LEGACY_LANGUAGE_RULES_RE = re.compile(
    r"\[Language Rules - CRITICAL\][\s\S]*?(?=\n\s*\n\s*\[|\Z)"
)


def load_global_system_prompt(char_name: str = "", user_name: str = "") -> str:
    from core.runtime_settings import language_instruction

    content = _cache.read_text(GLOBAL_PROMPT_PATH).strip()
    if not content:
        content = DEFAULT_GLOBAL_SYSTEM_PROMPT
    rules = language_instruction()
    if "{{language_rules}}" in content:
        content = content.replace("{{language_rules}}", rules)
    elif _LEGACY_LANGUAGE_RULES_RE.search(content):
        # Prompt lokal lama masih menulis aturan bahasa hardcoded; ganti blok
        # tersebut agar toggle !lang tetap berlaku.
        content = _LEGACY_LANGUAGE_RULES_RE.sub(lambda _: rules, content, count=1)
    return replace_placeholders(content, char_name=char_name, user_name=user_name)


# ============================================================
# Character-specific prompt overlay
# behaviour/CharacterPrompt/<char_id>.txt
# ============================================================


@dataclass(frozen=True)
class CharacterPrompt:
    """Hasil parsing overlay prompt karakter."""

    text: str = ""
    override: bool = False

    def __bool__(self) -> bool:
        return bool(self.text)


def character_prompt_path(char_id: str) -> Path:
    """Path overlay yang aman: hanya nama file di dalam folder overlay."""
    stem = Path(str(char_id or "").strip()).name
    safe = "".join(
        ch for ch in stem if ch not in _UNSAFE_NAME_CHARS and ord(ch) >= 32
    ).strip(" .")
    if not safe:
        return CHARACTER_PROMPT_DIR / "_invalid.txt"
    return CHARACTER_PROMPT_DIR / f"{safe}.txt"


def load_character_prompt(
    char_id: str, char_name: str = "", user_name: str = ""
) -> CharacterPrompt:
    """Muat overlay karakter.

    Default: *additive* ke global prompt. Bila baris pertama yang tidak kosong
    adalah ``[OVERRIDE]``, overlay menggantikan global prompt untuk karakter ini.
    """
    raw = _cache.read_text(character_prompt_path(char_id)).strip()
    if not raw:
        return CharacterPrompt()

    override = False
    lines = raw.splitlines()
    first_index = next((i for i, line in enumerate(lines) if line.strip()), None)
    if first_index is not None and lines[first_index].strip().upper() == OVERRIDE_MARKER:
        override = True
        lines = lines[:first_index] + lines[first_index + 1 :]
        raw = "\n".join(lines).strip()
    if not raw:
        return CharacterPrompt()

    return CharacterPrompt(
        text=replace_placeholders(raw, char_name=char_name, user_name=user_name),
        override=override,
    )


def merge_character_prompt(global_prompt: str, overlay: CharacterPrompt) -> str:
    """Gabungkan global prompt dengan overlay karakter sesuai prioritas."""
    base = (global_prompt or "").strip()
    if not overlay:
        return base
    if overlay.override:
        return overlay.text.strip()
    return f"{base}\n\n{overlay.text.strip()}".strip()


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
        raw = DEFAULT_TRIGGER_CONTENT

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
        raw = DEFAULT_TRIGGER_CONTENT

    triggers: list[str] = []
    for _, values in _iter_trigger_lines(raw):
        for item in values.split(","):
            trigger = item.strip()
            if trigger:
                triggers.append(trigger)
    return list(dict.fromkeys(triggers))
