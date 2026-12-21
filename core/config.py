from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
BEHAVIOUR_DIR = BASE_DIR / "behaviour"
CHARACTERS_DIR = BASE_DIR / "characters"
HISTORY_DIR = BASE_DIR / "history"
LOGS_DIR = BASE_DIR / "logs"
UI_DIR = BASE_DIR / "ui"
STYLE_PATH = UI_DIR / "style.txt"


def _load_env_file(path: Path) -> None:
    """Muat file .env sederhana tanpa dependency tambahan."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


_load_env_file(BASE_DIR / ".env")


def env_str(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def env_int(name: str, default: int) -> int:
    try:
        return int(env_str(name, str(default)))
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    try:
        return float(env_str(name, str(default)))
    except ValueError:
        return default


def env_bool(name: str, default: bool) -> bool:
    raw = env_str(name, "")
    if not raw:
        return default
    return raw.lower() not in {"0", "false", "no", "off"}


PERCHANCE_API_URL = env_str("PERCHANCE_API_URL", "http://127.0.0.1:8000")
PERCHANCE_BEARER_TOKEN = env_str("PERCHANCE_BEARER_TOKEN", "")
PERCHANCE_CDP_URL = env_str("PERCHANCE_CDP_URL", "http://127.0.0.1:9222").rstrip("/")
HTTP_TIMEOUT_SECONDS = env_float("PERCHANCE_HTTP_TIMEOUT", 300.0)
BRIDGE_STARTUP_WAIT_SECONDS = env_int("BRIDGE_STARTUP_WAIT", 90)
BRIDGE_MAX_CONNECTIONS = env_int("BRIDGE_MAX_CONNECTIONS", 20)
BRIDGE_MAX_KEEPALIVE = env_int("BRIDGE_MAX_KEEPALIVE", 10)

# Streaming balasan via /generate/stream (preview live di Discord lalu diformat).
STREAM_REPLIES = env_bool("STREAM_REPLIES", True)

# Format log runtime: "text" (default, ramah GUI monitor) atau "json" (terstruktur).
LOG_FORMAT = env_str("LOG_FORMAT", "text").strip().lower()
if LOG_FORMAT not in {"text", "json"}:
    LOG_FORMAT = "text"

# Group RP antar-karakter: konteks lintas bot + reaksi berantai saat nama disebut.
GROUP_RP_ENABLED = env_bool("GROUP_RP_ENABLED", True)
GROUP_CHAIN_MAX_DEPTH = env_int("GROUP_CHAIN_MAX_DEPTH", 2)
GROUP_MAX_TARGETS_PER_REPLY = env_int("GROUP_MAX_TARGETS_PER_REPLY", 2)
GROUP_REACTION_COOLDOWN = env_float("GROUP_REACTION_COOLDOWN", 12.0)

# Inisiatif group RP: karakter memulai topik saat channel sudah sepi.
GROUP_PROACTIVE_ENABLED = env_bool("GROUP_PROACTIVE_ENABLED", True)
GROUP_PROACTIVE_IDLE_SECONDS = env_float("GROUP_PROACTIVE_IDLE_SECONDS", 180.0)
GROUP_PROACTIVE_COOLDOWN = env_float("GROUP_PROACTIVE_COOLDOWN", 300.0)
GROUP_PROACTIVE_MAX_PER_HOUR = env_int("GROUP_PROACTIVE_MAX_PER_HOUR", 3)
GROUP_PROACTIVE_CHECK_INTERVAL = env_float("GROUP_PROACTIVE_CHECK_INTERVAL", 30.0)

# Scene adegan bersama & event acak (berlaku untuk 1+ karakter, termasuk DM).
SCENE_EVENTS_ENABLED = env_bool("SCENE_EVENTS_ENABLED", True)
SCENE_EVENT_CHANCE = env_float("SCENE_EVENT_CHANCE", 0.35)
# Tiap berapa putaran inisiatif dipakai untuk percakapan pasangan karakter.
PROACTIVE_PAIR_EVERY = env_int("PROACTIVE_PAIR_EVERY", 3)
# Cek/instruksikan batas identitas pembicara agar tidak menulis sebagai karakter lain.
CHARACTER_IDENTITY_CHECK = env_bool("CHARACTER_IDENTITY_CHECK", True)

# Pembersihan karakter/chat remote yatim di bridge saat bot utama startup.
ORPHAN_CLEANUP_ENABLED = env_bool("ORPHAN_CLEANUP_ENABLED", True)
ORPHAN_CLEANUP_GRACE_SECONDS = env_int("ORPHAN_CLEANUP_GRACE_SECONDS", 60)

# Status RPG: energi berkurang tiap giliran RP dan memicu mood Ngantuk saat rendah.
ENERGY_DECAY_PER_TURN = env_int("ENERGY_DECAY_PER_TURN", 2)
ENERGY_LOW_THRESHOLD = env_int("ENERGY_LOW_THRESHOLD", 20)
SLEEP_ENERGY_RESTORE = env_int("SLEEP_ENERGY_RESTORE", 100)

# Emotional state machine: decay cemburu/trust per giliran tanpa mention & ambang inisiatif.
EMOTION_JEALOUSY_DECAY_PER_TURN = env_int("EMOTION_JEALOUSY_DECAY_PER_TURN", 2)
EMOTION_TRUST_DECAY_PER_TURN = env_int("EMOTION_TRUST_DECAY_PER_TURN", 0)
EMOTION_PROACTIVE_THRESHOLD = env_int("EMOTION_PROACTIVE_THRESHOLD", 70)

# Default awal mode tombol pilihan Visual Novel (default off; bisa diubah via !vn).
VN_ENABLED_DEFAULT = env_bool("VN_ENABLED", False)

# Panjang dialog RP default; bisa diubah dari GUI Bot Monitor (!text tetap pendek).
RP_DIALOGUE_LENGTH_DEFAULT = env_str("RP_DIALOGUE_LENGTH", "medium").strip().lower()
if RP_DIALOGUE_LENGTH_DEFAULT not in {"short", "medium", "long"}:
    RP_DIALOGUE_LENGTH_DEFAULT = "medium"

DEFAULT_USER_NAME = env_str("DEFAULT_USER_NAME", "User") or "User"
DEFAULT_USER_PERSONA = env_str("DEFAULT_USER_PERSONA", "")

CHAT_TITLE_PREFIX = "Discord-"
CHAT_SETTINGS: dict[str, object] = {
    "num_messages": 1,
    "max_context_messages": 30,
    "top_n_lore": 6,
    "include_memory": True,
    "include_lore": True,
    "auto_memory": True,
    "auto_memory_every": 24,
}
CHAT_SETTINGS_VERSION = 1
MAX_MEMORY_CHARS = 6000


def ensure_directories() -> None:
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
