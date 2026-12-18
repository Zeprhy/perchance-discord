from __future__ import annotations

from typing import Any

from core.config import ENERGY_LOW_THRESHOLD, SLEEP_ENERGY_RESTORE

# --- Affinity ---
AFFINITY_MIN = -100
AFFINITY_MAX = 100
DEFAULT_AFFINITY = 0

# Perubahan affinity wajar untuk aksi Gift (+) dan Punishment (-).
ACTION_AFFINITY_DELTAS: dict[str, int] = {
    "!hug": 3,
    "!give": 5,
    "!pat": 2,
    "!massage": 3,
    "!kiss": 6,
    "!spank": -5,
    "!squeeze": -5,
    "!kick": -8,
}

# --- World State ---
WORLD_STATE_KEYS = ("location", "time_of_day", "atmosphere")
MAX_WORLD_FIELD_LEN = 200
MAX_STYLE_FIELD_LEN = 100

# --- Mood & Energy ---
ENERGY_MIN = 0
ENERGY_MAX = 100
DEFAULT_ENERGY = 100

DEFAULT_MOOD = "Netral"
MOODS = ("Netral", "Senang", "Salting", "Kesal", "Sedih", "Ngantuk", "Serius")

# --- Trust & Jealousy ---
TRUST_MIN = -100
TRUST_MAX = 100
DEFAULT_TRUST = 0

JEALOUSY_MIN = 0
JEALOUSY_MAX = 100
DEFAULT_JEALOUSY = 0

# --- Outfit & Mode ---
DEFAULT_OUTFIT = ""
DEFAULT_MODE = ""

# Efek aksi terhadap mood/energy/trust/jealousy.
ACTION_MOODS: dict[str, str] = {
    "!hug": "Senang",
    "!give": "Senang",
    "!pat": "Senang",
    "!massage": "Senang",
    "!kiss": "Salting",
    "!spank": "Kesal",
    "!squeeze": "Kesal",
    "!kick": "Sedih",
}

ACTION_ENERGY_DELTAS: dict[str, int] = {
    "!hug": 1,
    "!give": 6,
    "!pat": 1,
    "!massage": 12,
    "!kiss": 2,
    "!spank": -4,
    "!squeeze": -3,
    "!kick": -6,
}

ACTION_TRUST_DELTAS: dict[str, int] = {
    "!hug": 2,
    "!give": 4,
    "!pat": 1,
    "!massage": 2,
    "!kiss": 3,
    "!spank": -4,
    "!squeeze": -4,
    "!kick": -6,
}

ACTION_JEALOUSY_DELTAS: dict[str, int] = {
    "!hug": -2,
    "!give": -2,
    "!pat": -1,
    "!massage": -1,
    "!kiss": -5,
    "!spank": 2,
    "!squeeze": 2,
    "!kick": 5,
}

MENTION_JEALOUSY_DELTA = 15
MENTION_TRUST_DELTA = 3

# Panduan sikap singkat untuk Milestone Sikap (berdasarkan label affinity).
MILESTONE_PROMPTS: dict[str, str] = {
    "Dingin": "bersikap dingin, menjaga jarak, menjawab singkat, dan memanggil user secara formal.",
    "Canggung": "tampak canggung, ragu, kaku, dan belum banyak bicara.",
    "Kenalan": "bersikap ramah biasa seperti teman baru dengan sapaan sopan.",
    "Akrab": "bersikap hangat, akrab, lebih perhatian, dan memakai sapaan akrab.",
    "Dekat": "bersikap sangat dekat, mesra, penuh perhatian, dan memakai panggilan sayang.",
}


def _clamp_int(value: Any, minimum: int, maximum: int, default: int) -> int:
    if value is None or value == "":
        value = default
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(minimum, min(maximum, number))


def clamp_affinity(score: Any) -> int:
    return _clamp_int(score, AFFINITY_MIN, AFFINITY_MAX, DEFAULT_AFFINITY)


def clamp_energy(value: Any) -> int:
    return _clamp_int(value, ENERGY_MIN, ENERGY_MAX, DEFAULT_ENERGY)


def clamp_trust(value: Any) -> int:
    return _clamp_int(value, TRUST_MIN, TRUST_MAX, DEFAULT_TRUST)


def clamp_jealousy(value: Any) -> int:
    return _clamp_int(value, JEALOUSY_MIN, JEALOUSY_MAX, DEFAULT_JEALOUSY)


def normalize_text(value: Any, limit: int = MAX_STYLE_FIELD_LEN) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text[:limit]


def normalize_mood(value: Any) -> str:
    if isinstance(value, str):
        lowered = value.strip().lower()
        for mood in MOODS:
            if lowered == mood.lower():
                return mood
    return DEFAULT_MOOD


def default_world_state() -> dict[str, str]:
    return {key: "" for key in WORLD_STATE_KEYS}


def normalize_world_state(raw: Any) -> dict[str, str]:
    data = raw if isinstance(raw, dict) else {}
    return {
        key: normalize_text(data.get(key, ""), MAX_WORLD_FIELD_LEN)
        for key in WORLD_STATE_KEYS
    }


def default_gameplay_state() -> dict[str, Any]:
    return {
        "affinity": DEFAULT_AFFINITY,
        "world_state": default_world_state(),
        "mood": DEFAULT_MOOD,
        "energy": DEFAULT_ENERGY,
        "trust": DEFAULT_TRUST,
        "jealousy": DEFAULT_JEALOUSY,
        "outfit": DEFAULT_OUTFIT,
        "mode": DEFAULT_MODE,
    }


def normalize_gameplay_state(raw: Any) -> dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    return {
        "affinity": clamp_affinity(data.get("affinity", DEFAULT_AFFINITY)),
        "world_state": normalize_world_state(data.get("world_state")),
        "mood": normalize_mood(data.get("mood")),
        "energy": clamp_energy(data.get("energy", DEFAULT_ENERGY)),
        "trust": clamp_trust(data.get("trust", DEFAULT_TRUST)),
        "jealousy": clamp_jealousy(data.get("jealousy", DEFAULT_JEALOUSY)),
        "outfit": normalize_text(data.get("outfit", DEFAULT_OUTFIT)),
        "mode": normalize_text(data.get("mode", DEFAULT_MODE)),
    }


def affinity_label(score: Any) -> str:
    value = clamp_affinity(score)
    if value <= -40:
        return "Dingin"
    if value <= -10:
        return "Canggung"
    if value < 20:
        return "Kenalan"
    if value < 60:
        return "Akrab"
    return "Dekat"


def affinity_milestone_hint(score: Any) -> str:
    return MILESTONE_PROMPTS[affinity_label(score)]


def affinity_delta_for_action(canonical_cmd: str) -> int:
    return ACTION_AFFINITY_DELTAS.get(canonical_cmd, 0)


def format_affinity(score: Any) -> str:
    value = clamp_affinity(score)
    return f"{affinity_label(value)} ({value}/{AFFINITY_MAX})"


def format_world_state(world: Any) -> str:
    state = normalize_world_state(world)
    location = state["location"] or "belum ditentukan"
    time_of_day = state["time_of_day"] or "belum ditentukan"
    atmosphere = state["atmosphere"] or "belum ditentukan"
    return (
        f"**Lokasi:** {location}\n"
        f"**Waktu:** {time_of_day}\n"
        f"**Suasana:** {atmosphere}"
    )


def progress_bar(value: int, maximum: int = 100, width: int = 10) -> str:
    if maximum <= 0:
        return "▱" * width
    ratio = max(0.0, min(1.0, value / maximum))
    filled = int(round(ratio * width))
    return "▰" * filled + "▱" * (width - filled)


def format_mood_energy(mood: Any, energy: Any) -> str:
    value = clamp_energy(energy)
    return (
        f"**Mood:** {normalize_mood(mood)}\n"
        f"**Energi:** `{progress_bar(value)}` {value}%"
    )


def format_trust_jealousy(trust: Any, jealousy: Any) -> str:
    return (
        f"**Trust:** {clamp_trust(trust)}/{TRUST_MAX}\n"
        f"**Cemburu:** {clamp_jealousy(jealousy)}/{JEALOUSY_MAX}"
    )


def format_outfit_mode(outfit: Any, mode: Any) -> str:
    return (
        f"**Outfit:** {normalize_text(outfit) or 'default'}\n"
        f"**Mode:** {normalize_text(mode) or 'normal'}"
    )


def format_hud(state: Any) -> str:
    data = normalize_gameplay_state(state)
    energy = data["energy"]
    return (
        f"**Affinity:** {format_affinity(data['affinity'])} · "
        f"**Energi:** `{progress_bar(energy)}` {energy}% · "
        f"**Mood:** {data['mood']} · "
        f"**Outfit:** {data['outfit'] or 'default'} · "
        f"**Mode:** {data['mode'] or 'normal'}"
    )


def apply_action_effects(state: Any, canonical_cmd: str) -> dict[str, Any]:
    data = normalize_gameplay_state(state)
    affinity = clamp_affinity(
        data["affinity"] + ACTION_AFFINITY_DELTAS.get(canonical_cmd, 0)
    )
    energy = clamp_energy(
        data["energy"] + ACTION_ENERGY_DELTAS.get(canonical_cmd, 0)
    )
    trust = clamp_trust(data["trust"] + ACTION_TRUST_DELTAS.get(canonical_cmd, 0))
    jealousy = clamp_jealousy(
        data["jealousy"] + ACTION_JEALOUSY_DELTAS.get(canonical_cmd, 0)
    )
    mood = ACTION_MOODS.get(canonical_cmd) or data["mood"]
    if energy <= ENERGY_LOW_THRESHOLD:
        mood = "Ngantuk"
    return {
        "affinity": affinity,
        "mood": mood,
        "energy": energy,
        "trust": trust,
        "jealousy": jealousy,
    }


def apply_turn_effects(
    state: Any,
    *,
    other_names: list[str] | None = None,
    decay: int = 0,
) -> dict[str, Any]:
    data = normalize_gameplay_state(state)
    energy = clamp_energy(data["energy"] - max(0, int(decay)))
    trust = data["trust"]
    jealousy = data["jealousy"]
    mood = data["mood"]
    names = [name.strip() for name in (other_names or []) if name and name.strip()]
    if names:
        jealousy = clamp_jealousy(jealousy + MENTION_JEALOUSY_DELTA)
        trust = clamp_trust(trust - MENTION_TRUST_DELTA)
        mood = "Kesal"
    if energy <= ENERGY_LOW_THRESHOLD:
        mood = "Ngantuk"
    return {
        "mood": mood,
        "energy": energy,
        "trust": trust,
        "jealousy": jealousy,
    }


def apply_sleep_effects(state: Any, *, restore: Any = None) -> dict[str, Any]:
    """Efek istirahat karakter: energi pulih, mood tenang, lanjut pagi baru."""
    data = normalize_gameplay_state(state)
    restore_value = SLEEP_ENERGY_RESTORE if restore is None else restore
    energy = clamp_energy(restore_value)
    world = dict(data["world_state"])
    world["time_of_day"] = "pagi"
    world["atmosphere"] = "pagi hari yang tenang"
    mood = "Ngantuk" if energy <= ENERGY_LOW_THRESHOLD else "Netral"
    return {
        "energy": energy,
        "mood": mood,
        "world_state": normalize_world_state(world),
    }


def build_roleplay_context(
    state: Any,
    user_name: str = "",
    char_name: str = "",
) -> str:
    """Ringkasan padat world_state + status RPG untuk instruksi generate bridge."""
    data = normalize_gameplay_state(state)
    world = data["world_state"]
    score = data["affinity"]
    label = affinity_label(score)
    hint = affinity_milestone_hint(score)
    relation_target = user_name or "User"
    who = (
        f"{char_name} terhadap {relation_target}"
        if char_name
        else f"terhadap {relation_target}"
    )

    parts = [
        f"Lokasi: {world['location'] or 'belum ditentukan'}",
        f"Waktu: {world['time_of_day'] or 'belum ditentukan'}",
        f"Suasana: {world['atmosphere'] or 'belum ditentukan'}",
        f"Mood: {data['mood']}",
        f"Energi: {data['energy']}%",
        f"Trust: {data['trust']}",
        f"Cemburu: {data['jealousy']}",
    ]
    if data["outfit"]:
        parts.append(f"Outfit: {data['outfit']}")
    if data["mode"]:
        parts.append(f"Mode: {data['mode']}")
    return (
        "[WORLD STATE & RPG] "
        + " | ".join(parts)
        + f". Afinitas {who}: {label} ({score}/{AFFINITY_MAX}) — {hint} "
        "Jaga konsistensi adegan, mood, dan sikap dalam balasan."
    )
