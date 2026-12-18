from __future__ import annotations

from typing import Any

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

WORLD_STATE_KEYS = ("location", "time_of_day", "atmosphere")


def default_world_state() -> dict[str, str]:
    return {key: "" for key in WORLD_STATE_KEYS}


def normalize_world_state(raw: Any) -> dict[str, str]:
    data = raw if isinstance(raw, dict) else {}
    world: dict[str, str] = {}
    for key in WORLD_STATE_KEYS:
        value = data.get(key, "")
        world[key] = str(value).strip() if value is not None else ""
    return world


def clamp_affinity(score: Any) -> int:
    try:
        value = int(score or 0)
    except (TypeError, ValueError):
        value = DEFAULT_AFFINITY
    return max(AFFINITY_MIN, min(AFFINITY_MAX, value))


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


def build_roleplay_context(
    affinity: Any,
    world: Any,
    user_name: str = "",
    char_name: str = "",
) -> str:
    """Ringkasan padat world_state + affinity untuk instruksi generate bridge."""
    score = clamp_affinity(affinity)
    state = normalize_world_state(world)
    relation_target = user_name or "User"
    who = f"{char_name} terhadap {relation_target}" if char_name else f"terhadap {relation_target}"
    return (
        "[WORLD STATE & AFFINITY] "
        f"Lokasi: {state['location'] or 'belum ditentukan'} | "
        f"Waktu: {state['time_of_day'] or 'belum ditentukan'} | "
        f"Suasana: {state['atmosphere'] or 'belum ditentukan'} | "
        f"Afinitas {who}: {affinity_label(score)} ({score}/{AFFINITY_MAX}). "
        "Jaga konsistensi lokasi, waktu, suasana, dan kedekatan hubungan dalam balasan."
    )
