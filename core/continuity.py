from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Optional

from core.rpg_state import (
    WORLD_STATE_KEYS,
    build_roleplay_context,
    normalize_gameplay_state,
)

DAY_WORDS = ("pagi", "siang", "sore", "petang")
NIGHT_WORDS = ("malam",)

WORLD_FIELD_LABELS = {
    "location": "Lokasi",
    "time_of_day": "Waktu",
    "atmosphere": "Suasana",
}


@dataclass(frozen=True)
class ContinuityIssue:
    code: str
    message: str


@dataclass(frozen=True)
class ContinuityReport:
    issues: tuple[ContinuityIssue, ...] = ()
    context: str = ""

    @property
    def ok(self) -> bool:
        return not self.issues

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(issue.code for issue in self.issues)

    def warning_text(self) -> str:
        if self.ok:
            return ""
        lines = ["[KONTINUITAS ADEGAN — peringatan, bukan larangan]"]
        lines.extend(f"- {issue.message}" for issue in self.issues)
        lines.append(
            "Jaga detail lokasi, waktu, suasana, penampilan, dan mode karakter tetap "
            "konsisten dengan riwayat; jangan mengubah fakta adegan secara mendadak."
        )
        return "\n".join(lines)


def _time_bucket(text: str) -> Optional[str]:
    lowered = (text or "").lower()
    if any(word in lowered for word in NIGHT_WORDS):
        return "night"
    if any(word in lowered for word in DAY_WORDS):
        return "day"
    return None


def check_scene_continuity(
    state: Any,
    *,
    char_name: str = "",
    char_id: str = "",
    group: Optional[Any] = None,
    known_characters: Optional[Iterable[str]] = None,
) -> ContinuityReport:
    """Validasi ringan adegan sebelum generate (peringatan, bukan blocker)."""
    data = normalize_gameplay_state(state)
    world = data["world_state"]
    context = build_roleplay_context(state, char_name=char_name)
    issues: list[ContinuityIssue] = []

    for key in WORLD_STATE_KEYS:
        if not world.get(key):
            label = WORLD_FIELD_LABELS.get(key, key)
            issues.append(
                ContinuityIssue(f"missing_{key}", f"{label} adegan belum ditentukan.")
            )

    if not data["outfit"]:
        issues.append(
            ContinuityIssue("missing_outfit", "Outfit karakter belum ditentukan.")
        )
    if not data["mode"]:
        issues.append(
            ContinuityIssue("missing_mode", "Mode karakter belum ditentukan.")
        )

    clean_name = " ".join((char_name or "").split())
    if not clean_name:
        issues.append(
            ContinuityIssue("missing_character", "Nama karakter tidak tersedia.")
        )

    if group is not None:
        registered_fn = getattr(group, "registered_characters", None)
        registered: dict[str, str] = {}
        if callable(registered_fn):
            try:
                raw = registered_fn()
                if isinstance(raw, dict):
                    registered = {str(key): str(value) for key, value in raw.items()}
            except Exception:
                registered = {}
        if registered:
            if char_id:
                present = char_id in registered
            else:
                present = any(
                    clean_name.casefold() == name.casefold()
                    for name in registered.values()
                )
            if not present:
                issues.append(
                    ContinuityIssue(
                        "character_not_registered",
                        f"Karakter {clean_name or char_id} tidak terdaftar di koordinator group RP.",
                    )
                )

    if known_characters is not None and clean_name:
        known = {
            str(name).strip().casefold()
            for name in known_characters
            if str(name).strip()
        }
        if known and clean_name.casefold() not in known:
            issues.append(
                ContinuityIssue(
                    "character_unknown",
                    f"Karakter {clean_name} tidak termasuk karakter yang dikenal di adegan ini.",
                )
            )

    time_bucket = _time_bucket(world.get("time_of_day", ""))
    atmosphere_bucket = _time_bucket(world.get("atmosphere", ""))
    if time_bucket and atmosphere_bucket and time_bucket != atmosphere_bucket:
        issues.append(
            ContinuityIssue(
                "time_conflict",
                f"Waktu '{world['time_of_day']}' bertentangan dengan suasana "
                f"'{world['atmosphere']}'.",
            )
        )

    return ContinuityReport(tuple(issues), context)


def continuity_warning(
    state: Any,
    *,
    char_name: str = "",
    char_id: str = "",
    group: Optional[Any] = None,
    known_characters: Optional[Iterable[str]] = None,
) -> str:
    return check_scene_continuity(
        state,
        char_name=char_name,
        char_id=char_id,
        group=group,
        known_characters=known_characters,
    ).warning_text()
