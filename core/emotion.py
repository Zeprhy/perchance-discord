"""Emotional state machine eksplisit untuk status RPG karakter.

Semua perubahan mood/energy/trust/jealousy dari aksi, giliran, mention
karakter lain, dan tidur melewati satu entry point: ``apply_event``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.config import (
    EMOTION_JEALOUSY_DECAY_PER_TURN,
    EMOTION_PROACTIVE_THRESHOLD,
    EMOTION_TRUST_DECAY_PER_TURN,
    ENERGY_LOW_THRESHOLD,
    SLEEP_ENERGY_RESTORE,
)
from core.rpg_state import (
    ACTION_AFFINITY_DELTAS,
    ACTION_ENERGY_DELTAS,
    ACTION_JEALOUSY_DELTAS,
    ACTION_MOODS,
    ACTION_TRUST_DELTAS,
    DEFAULT_ENERGY,
    DEFAULT_JEALOUSY,
    DEFAULT_MOOD,
    DEFAULT_TRUST,
    MENTION_JEALOUSY_DELTA,
    MENTION_TRUST_DELTA,
    clamp_affinity,
    clamp_energy,
    clamp_jealousy,
    clamp_trust,
    normalize_gameplay_state,
    normalize_world_state,
)

# Tabel transisi mood (trigger -> mood baru); prioritas rendah-energi selalu menang.
MOOD_TRANSITIONS: dict[str, str] = dict(ACTION_MOODS)
PRIORITY_MOOD_RULES: tuple[tuple[str, str], ...] = (
    ("energy_low", "Ngantuk"),
    ("mention_other", "Kesal"),
)


@dataclass(frozen=True)
class EmotionalState:
    """Snapshot terstruktur dari status emosi karakter."""

    mood: str = DEFAULT_MOOD
    energy: int = DEFAULT_ENERGY
    trust: int = DEFAULT_TRUST
    jealousy: int = DEFAULT_JEALOUSY

    @classmethod
    def from_state(cls, state: Any) -> "EmotionalState":
        data = normalize_gameplay_state(state)
        return cls(
            mood=data["mood"],
            energy=data["energy"],
            trust=data["trust"],
            jealousy=data["jealousy"],
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "mood": self.mood,
            "energy": self.energy,
            "trust": self.trust,
            "jealousy": self.jealousy,
        }


@dataclass(frozen=True)
class EmotionEvent:
    """Event yang memicu transisi emosi.

    kind: ``action`` (value = command kanonik), ``turn`` (decay/other_names),
    atau ``sleep`` (restore opsional).
    """

    kind: str
    value: str = ""
    other_names: tuple[str, ...] = ()
    decay: int = 0
    restore: int | None = None


def _apply_priority(mood: str, energy: int) -> str:
    """Energi rendah mengalahkan mood lain (mis. Ngantuk mengalahkan Salting)."""
    if energy <= ENERGY_LOW_THRESHOLD:
        return "Ngantuk"
    return mood


def _apply_action(data: dict[str, Any], canonical_cmd: str) -> dict[str, Any]:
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
    mood = MOOD_TRANSITIONS.get(canonical_cmd) or data["mood"]
    mood = _apply_priority(mood, energy)
    return {
        "affinity": affinity,
        "mood": mood,
        "energy": energy,
        "trust": trust,
        "jealousy": jealousy,
    }


def _apply_turn(
    data: dict[str, Any],
    *,
    other_names: tuple[str, ...],
    decay: int,
) -> dict[str, Any]:
    energy = clamp_energy(data["energy"] - max(0, int(decay)))
    trust = data["trust"]
    jealousy = data["jealousy"]
    mood = data["mood"]
    names = [
        str(name).strip()
        for name in (other_names or ())
        if name and str(name).strip()
    ]
    if names:
        jealousy = clamp_jealousy(jealousy + MENTION_JEALOUSY_DELTA)
        trust = clamp_trust(trust - MENTION_TRUST_DELTA)
        mood = "Kesal"
    else:
        jealousy = clamp_jealousy(
            jealousy - max(0, int(EMOTION_JEALOUSY_DECAY_PER_TURN))
        )
        trust = clamp_trust(trust - max(0, int(EMOTION_TRUST_DECAY_PER_TURN)))
    mood = _apply_priority(mood, energy)
    return {
        "mood": mood,
        "energy": energy,
        "trust": trust,
        "jealousy": jealousy,
    }


def _apply_sleep(data: dict[str, Any], restore: Any) -> dict[str, Any]:
    restore_value = SLEEP_ENERGY_RESTORE if restore is None else restore
    energy = clamp_energy(restore_value)
    world = dict(data["world_state"])
    world["time_of_day"] = "pagi"
    world["atmosphere"] = "pagi hari yang tenang"
    mood = _apply_priority("Netral", energy)
    return {
        "energy": energy,
        "mood": mood,
        "world_state": normalize_world_state(world),
    }


def apply_event(state: Any, event: EmotionEvent) -> dict[str, Any]:
    """Terapkan satu event emosi dan kembalikan field yang berubah."""
    data = normalize_gameplay_state(state)
    kind = (event.kind or "").strip().lower()
    if kind == "action":
        return _apply_action(data, event.value)
    if kind == "turn":
        return _apply_turn(
            data, other_names=event.other_names, decay=event.decay
        )
    if kind == "sleep":
        return _apply_sleep(data, event.restore)
    raise ValueError(f"Jenis event emosi tidak dikenal: {event.kind!r}")


def is_proactive_ready(
    state: Any, *, threshold: int | None = None
) -> bool:
    """Apakah energi karakter cukup untuk memulai inisiatif proaktif."""
    data = normalize_gameplay_state(state)
    limit = (
        EMOTION_PROACTIVE_THRESHOLD
        if threshold is None
        else int(threshold)
    )
    return data["energy"] > limit
