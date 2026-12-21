"""Scene adegan bersama per channel untuk roleplay multi-karakter."""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

from core.state import StateStore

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


class SceneCoordinator:
    """Menyimpan state adegan bersama per channel, opsional persisten ke JSON."""

    def __init__(self, state_path: Optional[Path] = None) -> None:
        self._scenes: dict[str, SceneState] = {}
        self._store = StateStore(Path(state_path)) if state_path is not None else None
        self._load()

    def _load(self) -> None:
        if self._store is None:
            return
        data = self._store.load()
        raw_scenes = data.get("scenes")
        if not isinstance(raw_scenes, dict):
            return
        for key, raw in raw_scenes.items():
            self._scenes[str(key)] = normalize_scene(raw)

    def _save(self) -> None:
        if self._store is None:
            return
        self._store.save(
            {"scenes": {key: scene.as_dict() for key, scene in self._scenes.items()}}
        )

    @staticmethod
    def _key(channel_id: Any) -> str:
        return str(channel_id)

    def get(self, channel_id: Any) -> SceneState:
        key = self._key(channel_id)
        scene = self._scenes.get(key)
        if scene is None:
            scene = SceneState()
            self._scenes[key] = scene
        return scene

    def set_scene(
        self,
        channel_id: Any,
        *,
        location: Optional[str] = None,
        time_of_day: Optional[str] = None,
        atmosphere: Optional[str] = None,
    ) -> SceneState:
        scene = self.get(channel_id)
        if location is not None:
            scene.location = _clean(location, MAX_SCENE_FIELD_LEN)
        if time_of_day is not None:
            scene.time_of_day = _clean(time_of_day, MAX_SCENE_FIELD_LEN)
        if atmosphere is not None:
            scene.atmosphere = _clean(atmosphere, MAX_SCENE_FIELD_LEN)
        self._save()
        return scene

    def add_active(self, channel_id: Any, char_id: str) -> SceneState:
        scene = self.get(channel_id)
        char = _clean(char_id, MAX_SCENE_FIELD_LEN)
        if char and char not in scene.active_characters:
            scene.active_characters.append(char)
            if len(scene.active_characters) > MAX_ACTIVE_CHARACTERS:
                del scene.active_characters[: -MAX_ACTIVE_CHARACTERS]
            self._save()
        return scene

    def set_active(self, channel_id: Any, char_ids: Iterable[str]) -> SceneState:
        scene = self.get(channel_id)
        cleaned: list[str] = []
        for item in char_ids:
            char = _clean(item, MAX_SCENE_FIELD_LEN)
            if char and char not in cleaned:
                cleaned.append(char)
        scene.active_characters = cleaned[:MAX_ACTIVE_CHARACTERS]
        self._save()
        return scene

    def remove_active(self, channel_id: Any, char_id: str) -> SceneState:
        """Keluarkan satu karakter dari daftar aktif scene (idempoten)."""
        scene = self.get(channel_id)
        char = _clean(char_id, MAX_SCENE_FIELD_LEN)
        if char and char in scene.active_characters:
            scene.active_characters = [
                item for item in scene.active_characters if item != char
            ]
            self._save()
        return scene

    def push_event(
        self, channel_id: Any, description: str, kind: str = "ambient"
    ) -> Optional[SceneEvent]:
        scene = self.get(channel_id)
        event = record_event(scene, description, kind)
        if event is not None:
            self._save()
        return event

    def context(self, channel_id: Any) -> str:
        scene = self._scenes.get(self._key(channel_id))
        if scene is None:
            return ""
        return format_scene_context(scene)

    def trigger_random_event(self, channel_id: Any, rng: Any = None) -> SceneEvent:
        event = generate_random_event(rng)
        self.push_event(channel_id, event.description, event.kind)
        return event

    def maybe_random_event(
        self,
        channel_id: Any,
        *,
        rng: Any = None,
        chance: Optional[float] = None,
        enabled: Optional[bool] = None,
    ) -> Optional[SceneEvent]:
        if enabled is None or chance is None:
            from core import config

            if enabled is None:
                enabled = getattr(config, "SCENE_EVENTS_ENABLED", True)
            if chance is None:
                chance = getattr(config, "SCENE_EVENT_CHANCE", 0.35)
        if not enabled:
            return None
        try:
            chance_value = float(chance)
        except (TypeError, ValueError):
            chance_value = 0.0
        if chance_value <= 0.0:
            return None
        if chance_value < 1.0:
            generator = rng if rng is not None else random
            if generator.random() >= chance_value:
                return None
        return self.trigger_random_event(channel_id, rng)
