"""Jadwal/calendar event cerita yang bisa diterapkan ke world_state karakter."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

MAX_TITLE_LEN = 120
MAX_FIELD_LEN = 200
MAX_RECURRING_LEN = 40


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


@dataclass(frozen=True)
class ScheduleEvent:
    """Satu event jadwal cerita (mis. festival sekolah setiap sore)."""

    title: str
    time_of_day: str = ""
    location: str = ""
    atmosphere: str = ""
    recurring: str = ""

    def as_dict(self) -> dict[str, str]:
        return {
            "title": self.title,
            "time_of_day": self.time_of_day,
            "location": self.location,
            "atmosphere": self.atmosphere,
            "recurring": self.recurring,
        }


def _normalize_event(raw: Any) -> ScheduleEvent | None:
    if isinstance(raw, ScheduleEvent):
        data = raw.as_dict()
    elif isinstance(raw, dict):
        data = raw
    else:
        return None
    title = _clean(data.get("title"), MAX_TITLE_LEN)
    if not title:
        return None
    return ScheduleEvent(
        title=title,
        time_of_day=_clean(data.get("time_of_day"), MAX_FIELD_LEN),
        location=_clean(data.get("location"), MAX_FIELD_LEN),
        atmosphere=_clean(data.get("atmosphere"), MAX_FIELD_LEN),
        recurring=_clean(data.get("recurring"), MAX_RECURRING_LEN),
    )


def list_events(state: dict[str, Any]) -> list[ScheduleEvent]:
    """Ambil daftar event jadwal dari state (mengabaikan entri rusak)."""
    raw = state.get("schedule") if isinstance(state, dict) else None
    if not isinstance(raw, list):
        return []
    events: list[ScheduleEvent] = []
    for item in raw:
        event = _normalize_event(item)
        if event is not None:
            events.append(event)
    return events


def _store_events(state: dict[str, Any], events: list[ScheduleEvent]) -> None:
    state["schedule"] = [event.as_dict() for event in events]


def add_event(
    state: dict[str, Any], event: ScheduleEvent
) -> list[ScheduleEvent]:
    """Tambah event ke state; duplikat (title, time_of_day) diabaikan."""
    normalized = _normalize_event(event)
    if normalized is None:
        raise ValueError("Judul event jadwal tidak boleh kosong.")
    events = list_events(state)
    key = (normalized.title.lower(), normalized.time_of_day.lower())
    if not any(
        (item.title.lower(), item.time_of_day.lower()) == key for item in events
    ):
        events.append(normalized)
    _store_events(state, events)
    return events


def remove_event(state: dict[str, Any], index: int) -> ScheduleEvent | None:
    """Hapus event berdasarkan indeks 0-based; kembalikan event yang dihapus."""
    events = list_events(state)
    if index < 0 or index >= len(events):
        return None
    removed = events.pop(index)
    _store_events(state, events)
    return removed


def apply_event_to_world(
    state: dict[str, Any], event: ScheduleEvent
) -> dict[str, str]:
    """Kembalikan field world_state non-kosong dari event untuk diterapkan."""
    normalized = _normalize_event(event)
    if normalized is None:
        return {}
    fields: dict[str, str] = {}
    if normalized.time_of_day:
        fields["time_of_day"] = normalized.time_of_day
    if normalized.location:
        fields["location"] = normalized.location
    if normalized.atmosphere:
        fields["atmosphere"] = normalized.atmosphere
    return fields
