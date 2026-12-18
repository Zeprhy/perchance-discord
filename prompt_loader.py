from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
BEHAVIOUR_DIR = BASE_DIR / "behaviour"
GLOBAL_PROMPT_PATH = BEHAVIOUR_DIR / "GlobalSystemPrompt.txt"
USER_PERSONA_PATH = BEHAVIOUR_DIR / "UserPersona.txt"
TRIGGER_PATH = BEHAVIOUR_DIR / "Trigger.txt"


def replace_placeholders(teks: str, char_name: str = "", user_name: str = "") -> str:
    if char_name:
        teks = teks.replace("{{char}}", char_name).replace("{{Char}}", char_name)
    if user_name:
        teks = teks.replace("{{user}}", user_name).replace("{{User}}", user_name)
    return teks


def load_global_system_prompt(char_name: str = "", user_name: str = "") -> str:
    if not GLOBAL_PROMPT_PATH.exists():
        return ""

    content = GLOBAL_PROMPT_PATH.read_text(encoding="utf-8").strip()
    if not content:
        return ""

    return replace_placeholders(content, char_name=char_name, user_name=user_name)


def merge_rules(base_rules: list[str] | None, global_prompt: str) -> list[str]:
    rules = list(base_rules) if base_rules else []
    if global_prompt:
        rules.append(global_prompt)
    return rules


def load_user_persona(default_name: str = "User", default_desc: str = "") -> tuple[str, str]:
    if not USER_PERSONA_PATH.exists():
        return default_name, default_desc

    raw = USER_PERSONA_PATH.read_text(encoding="utf-8")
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
    USER_PERSONA_PATH.write_text(text, encoding="utf-8")


def load_triggers_for_character(char_id: str, char_name: str) -> list[str]:
    if not TRIGGER_PATH.exists():
        return []

    targets = {char_id.strip().lower(), char_name.strip().lower()}
    triggers: list[str] = []

    for line in TRIGGER_PATH.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        if "=" in stripped:
            key, values = stripped.split("=", 1)
            key_clean = key.strip().lower()
            if key_clean == "*" or key_clean in targets:
                for item in values.split(","):
                    t = item.strip()
                    if t:
                        triggers.append(t)
        else:
            for item in stripped.split(","):
                t = item.strip()
                if t:
                    triggers.append(t)

    return list(dict.fromkeys(triggers))