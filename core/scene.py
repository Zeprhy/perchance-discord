"""Scene adegan bersama per channel untuk roleplay multi-karakter."""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Optional

MAX_SCENE_FIELD_LEN = 200
MAX_SCENE_EVENTS = 8
MAX_ACTIVE_CHARACTERS = 12
MAX_EVENT_KIND_LEN = 40

SCENE_EVENT_TEMPLATES: tuple[str, ...] = (
    "Angin berhembus dingin dan menggoyahkan dedaunan di sekitar.",
    "Lampu di sekitar meredup sejenak lalu menyala kembali.",
    "Suara langkah kaki samar terdengar dari kejauhan.",
    "Aroma hangat kopi/teh tiba-tiba tercium di udara.",
    "Langit mendung dan gerimis mulai turun perlahan.",
    "Suasana sekitar tiba-tiba menjadi lebih hening.",
    "Sebuah benda kecil jatuh dan bergulir di dekat mereka.",
    "Cahaya matahari menembus celah dan menyorot sudut ruangan.",
)


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


@dataclass(frozen=True)
class SceneEvent:
    """Satu peristiwa adegan yang terjadi di channel."""

    description: str
    kind: str = "ambient"

    def as_dict(self) -> dict[str, str]:
        return {"description": self.description, "kind": self.kind}


@dataclass
class SceneState:
    """State adegan bersama untuk satu channel."""

    location: str = ""
    time_of_day: str = ""
    atmosphere: str = ""
    active_characters: list[str] = field(default_factory=list)
    events: list[SceneEvent] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "location": self.location,
            "time_of_day": self.time_of_day,
            "atmosphere": self.atmosphere,
            "active_characters": list(self.active_characters),
            "events": [event.as_dict() for event in self.events],
        }


def _normalize_event(raw: Any) -> Optional[SceneEvent]:
    if isinstance(raw, SceneEvent):
        description = _clean(raw.description, MAX_SCENE_FIELD_LEN)
        kind = _clean(raw.kind, MAX_EVENT_KIND_LEN) or "ambient"
    elif isinstance(raw, dict):
        description = _clean(raw.get("description"), MAX_SCENE_FIELD_LEN)
        kind = _clean(raw.get("kind"), MAX_EVENT_KIND_LEN) or "ambient"
    else:
        return None
    if not description:
        return None
    return SceneEvent(description=description, kind=kind)


def normalize_scene(raw: Any) -> SceneState:
    """Normalisasi state scene dari dict/SceneState; input rusak diabaikan."""
    if isinstance(raw, SceneState):
        data: dict[str, Any] = raw.as_dict()
    elif isinstance(raw, dict):
        data = raw
    else:
        data = {}

    active_raw = data.get("active_characters")
    active_characters: list[str] = []
    if isinstance(active_raw, (list, tuple)):
        for item in active_raw:
            char = _clean(item, MAX_SCENE_FIELD_LEN)
            if char and char not in active_characters:
                active_characters.append(char)
    active_characters = active_characters[:MAX_ACTIVE_CHARACTERS]

    events_raw = data.get("events")
    events: list[SceneEvent] = []
    if isinstance(events_raw, (list, tuple)):
        for item in events_raw:
            event = _normalize_event(item)
            if event is not None:
                events.append(event)
    events = events[-MAX_SCENE_EVENTS:]

    return SceneState(
        location=_clean(data.get("location"), MAX_SCENE_FIELD_LEN),
        time_of_day=_clean(data.get("time_of_day"), MAX_SCENE_FIELD_LEN),
        atmosphere=_clean(data.get("atmosphere"), MAX_SCENE_FIELD_LEN),
        active_characters=active_characters,
        events=events,
    )


def format_scene_context(scene: Any) -> str:
    """Blok konteks scene untuk disuntik ke prompt karakter; kosong bila tak ada isi."""
    data = normalize_scene(scene)
    if not (
        data.location
        or data.time_of_day
        or data.atmosphere
        or data.active_characters
        or data.events
    ):
        return ""

    lines = ["[SCENE ADEGAN BERSAMA]"]
    if data.location:
        lines.append(f"Lokasi: {data.location}")
    if data.time_of_day:
        lines.append(f"Waktu: {data.time_of_day}")
    if data.atmosphere:
        lines.append(f"Suasana: {data.atmosphere}")
    if data.active_characters:
        lines.append(f"Karakter aktif: {', '.join(data.active_characters)}")
    if data.events:
        lines.append("Event terakhir:")
        lines.extend(f"- {event.description}" for event in data.events)
    lines.append(
        "Jaga konsistensi adegan, suasana, dan kehadiran karakter dalam balasan."
    )
    return "\n".join(lines)


def record_event(
    scene: SceneState, description: str, kind: str = "ambient"
) -> Optional[SceneEvent]:
    """Tambahkan event ke scene dan batasi riwayat ke event terbaru."""
    clean_description = _clean(description, MAX_SCENE_FIELD_LEN)
    if not clean_description:
        return None
    event = SceneEvent(
        description=clean_description,
        kind=_clean(kind, MAX_EVENT_KIND_LEN) or "ambient",
    )
    scene.events.append(event)
    if len(scene.events) > MAX_SCENE_EVENTS:
        del scene.events[: -MAX_SCENE_EVENTS]
    return event


def generate_random_event(rng: Any = None) -> SceneEvent:
    """Pilih satu event adegan acak (deterministik bila rng diberi)."""
    generator = rng if rng is not None else random
    return SceneEvent(description=generator.choice(SCENE_EVENT_TEMPLATES))
