from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
GLOBAL_PROMPT_PATH = BASE_DIR / "behaviour" / "GlobalSystemPrompt.txt"


def load_global_system_prompt(char_name: str = "", user_name: str = "") -> str:
    if not GLOBAL_PROMPT_PATH.exists():
        return ""

    content = GLOBAL_PROMPT_PATH.read_text(encoding="utf-8").strip()
    if not content:
        return ""

    if char_name:
        content = content.replace("{{char}}", char_name).replace("{{Char}}", char_name)
    if user_name:
        content = content.replace("{{user}}", user_name).replace("{{User}}", user_name)

    return content


def merge_rules(base_rules: list[str] | None, global_prompt: str) -> list[str]:
    rules = list(base_rules) if base_rules else []
    if global_prompt:
        rules.append(global_prompt)
    return rules