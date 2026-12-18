"""Kompatibilitas: seluruh logika state gameplay kini berada di core.rpg_state."""

from core.rpg_state import (
    ACTION_AFFINITY_DELTAS,
    AFFINITY_MAX,
    AFFINITY_MIN,
    DEFAULT_AFFINITY,
    WORLD_STATE_KEYS,
    affinity_delta_for_action,
    affinity_label,
    build_roleplay_context,
    clamp_affinity,
    default_world_state,
    format_affinity,
    format_world_state,
    normalize_world_state,
)

__all__ = [
    "ACTION_AFFINITY_DELTAS",
    "AFFINITY_MAX",
    "AFFINITY_MIN",
    "DEFAULT_AFFINITY",
    "WORLD_STATE_KEYS",
    "affinity_delta_for_action",
    "affinity_label",
    "build_roleplay_context",
    "clamp_affinity",
    "default_world_state",
    "format_affinity",
    "format_world_state",
    "normalize_world_state",
]
