"""Pengaturan Nudge (kontrol interaksi otomatis) per-channel, disimpan via StateStore."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from core.config import (
    GROUP_PROACTIVE_COOLDOWN,
    GROUP_PROACTIVE_ENABLED,
    GROUP_PROACTIVE_IDLE_SECONDS,
    GROUP_PROACTIVE_MAX_PER_HOUR,
    PROACTIVE_PAIR_EVERY,
    SCENE_EVENT_CHANCE,
    SCENE_EVENTS_ENABLED,
)
from core.state import StateStore

# Talkativeness -> probabilitas kesempatan inisiatif (setelah cek eligibility).
# Cooldown, idle threshold, dan hourly limit tetap hard limits; ini hanya
# menentukan apakah inisiatif terjadi di siklus yang layak.
TALKATIVENESS_PROBABILITY: dict[str, float] = {
    "silent": 0.05,
    "shy": 0.25,
    "balanced": 0.50,
    "talkative": 0.75,
    "very_talkative": 0.95,
}

# Scene event frequency -> peluang event acak.
SCENE_EVENT_FREQUENCY_CHANCE: dict[str, float] = {
    "rare": 0.10,
    "occasional": 0.35,
    "frequent": 0.60,
    "very_frequent": 0.85,
}


def _frequency_from_chance(chance: float) -> str:
    best = "occasional"
    best_diff = abs(chance - SCENE_EVENT_FREQUENCY_CHANCE["occasional"])
    for freq, val in SCENE_EVENT_FREQUENCY_CHANCE.items():
        diff = abs(chance - val)
        if diff < best_diff:
            best_diff = diff
            best = freq
    return best


@dataclass
class NudgeSettings:
    """Pengaturan Nudge untuk satu channel."""

    enabled: bool = True
    talkativeness: str = "balanced"
    talkativeness_value: Optional[int] = None
    scene_event_frequency: str = "occasional"
    allow_character_to_character: bool = True
    allow_character_to_user: bool = True
    allow_solo_activity: bool = True
    allow_random_scene_events: bool = True
    idle_seconds: float = 180.0
    cooldown: float = 300.0
    max_per_hour: int = 3
    min_scene_event_interval: float = 60.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "talkativeness": self.talkativeness,
            "talkativeness_value": self.talkativeness_value,
            "scene_event_frequency": self.scene_event_frequency,
            "allow_character_to_character": self.allow_character_to_character,
            "allow_character_to_user": self.allow_character_to_user,
            "allow_solo_activity": self.allow_solo_activity,
            "allow_random_scene_events": self.allow_random_scene_events,
            "idle_seconds": self.idle_seconds,
            "cooldown": self.cooldown,
            "max_per_hour": self.max_per_hour,
            "min_scene_event_interval": self.min_scene_event_interval,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "NudgeSettings":
        return cls(
            enabled=bool(data.get("enabled", True)),
            talkativeness=str(data.get("talkativeness", "balanced")),
            talkativeness_value=data.get("talkativeness_value"),
            scene_event_frequency=str(data.get("scene_event_frequency", "occasional")),
            allow_character_to_character=bool(
                data.get("allow_character_to_character", True)
            ),
            allow_character_to_user=bool(data.get("allow_character_to_user", True)),
            allow_solo_activity=bool(data.get("allow_solo_activity", True)),
            allow_random_scene_events=bool(
                data.get("allow_random_scene_events", True)
            ),
            idle_seconds=float(data.get("idle_seconds", 180.0)),
            cooldown=float(data.get("cooldown", 300.0)),
            max_per_hour=int(data.get("max_per_hour", 3)),
            min_scene_event_interval=float(
                data.get("min_scene_event_interval", 60.0)
            ),
        )


def apply_settings_to_coordinator(
    settings: NudgeSettings,
    coordinator: Any,
    *,
    pair_every: int = PROACTIVE_PAIR_EVERY,
) -> None:
    """Terapkan snapshot NudgeSettings ke atribut runtime RPGroupCoordinator.

    Fungsi ini tidak melakukan I/O dan tidak memulai loop; pemanggil yang
    bertanggung jawab memastikan coordinator berada pada channel yang tepat.
    """
    coordinator.proactive_enabled = bool(settings.enabled)
    coordinator.scene_event_chance = SCENE_EVENT_FREQUENCY_CHANCE.get(
        settings.scene_event_frequency,
        SCENE_EVENT_FREQUENCY_CHANCE["occasional"],
    )
    coordinator.pair_every = (
        pair_every if settings.allow_character_to_character else None
    )
    coordinator.proactive_idle_seconds = float(settings.idle_seconds)
    coordinator.proactive_cooldown = float(settings.cooldown)
    coordinator.proactive_max_per_hour = int(settings.max_per_hour)
    coordinator.scene_events_enabled = bool(settings.allow_random_scene_events)


class NudgeSettingsStore:
    """Penyimpanan pengaturan Nudge per-channel via StateStore (JSON atomic)."""

    def __init__(self, state_path: Optional[Path] = None) -> None:
        self._store = StateStore(state_path) if state_path is not None else None
        self._overrides: dict[str, NudgeSettings] = {}
        self._sig: Optional[tuple[int, int]] = None
        self._load()

    def _file_sig(self) -> Optional[tuple[int, int]]:
        """Signature (mtime_ns, size) file penyimpanan, atau None bila tak ada."""
        if self._store is None:
            return None
        try:
            stat = self._store.path.stat()
        except OSError:
            return None
        return (stat.st_mtime_ns, stat.st_size)

    def _reload_from_disk(self) -> None:
        """Muat ulang seluruh override dari disk (sumber kebenaran)."""
        self._overrides = {}
        if self._store is None:
            self._sig = None
            return
        data = self._store.load()
        raw_channels = data.get("channels")
        if isinstance(raw_channels, dict):
            for key, raw in raw_channels.items():
                if isinstance(raw, dict):
                    self._overrides[str(key)] = NudgeSettings.from_dict(raw)
        self._sig = self._file_sig()

    def _load(self) -> None:
        """Muat ulang dari disk (force)."""
        self._reload_from_disk()

    def reload(self) -> None:
        """Publik: paksa baca ulang dari disk (mis. setelah proses lain menulis)."""
        self._reload_from_disk()

    def _refresh_if_changed(self) -> None:
        """Muat ulang dari disk bila isi file berubah (mis. tulis dari GUI/proses lain)."""
        if self._store is None:
            return
        sig = self._file_sig()
        if sig != self._sig:
            self._reload_from_disk()

    def _save(self) -> bool:
        if self._store is None:
            return True
        return self._store.save(
            {
                "channels": {
                    key: settings.as_dict()
                    for key, settings in self._overrides.items()
                },
                "settings_version": 1,
            }
        )

    @staticmethod
    def _key(channel_id: Any) -> str:
        return str(channel_id)

    def _defaults(self) -> NudgeSettings:
        """Bangun default dari .env (bukan hard-coded dataclass default)."""
        return NudgeSettings(
            enabled=bool(GROUP_PROACTIVE_ENABLED),
            talkativeness="balanced",
            talkativeness_value=None,
            scene_event_frequency=_frequency_from_chance(
                float(SCENE_EVENT_CHANCE)
            ),
            allow_character_to_character=bool(PROACTIVE_PAIR_EVERY),
            allow_character_to_user=True,
            allow_solo_activity=True,
            allow_random_scene_events=bool(SCENE_EVENTS_ENABLED),
            idle_seconds=float(GROUP_PROACTIVE_IDLE_SECONDS),
            cooldown=float(GROUP_PROACTIVE_COOLDOWN),
            max_per_hour=int(GROUP_PROACTIVE_MAX_PER_HOUR),
            min_scene_event_interval=60.0,
        )

    def get(self, channel_id: Any) -> NudgeSettings:
        self._refresh_if_changed()
        key = self._key(channel_id)
        override = self._overrides.get(key)
        if override is not None:
            return override
        return self._defaults()

    def set(self, channel_id: Any, settings: NudgeSettings) -> bool:
        key = self._key(channel_id)
        self._overrides[key] = settings
        if self._save():
            self._sig = self._file_sig()
            return True
        # Simpan gagal: muat ulang dari disk segera sehingga nilai yang belum
        # tersimpan tidak ada di memori (tidak boleh bocor lewat get()).
        self._reload_from_disk()
        return False

    def reset(self, channel_id: Any) -> bool:
        key = self._key(channel_id)
        self._overrides.pop(key, None)
        if self._save():
            self._sig = self._file_sig()
            return True
        self._reload_from_disk()
        return False

    def effective_enabled(
        self, channel_id: Any, global_proactive_enabled: Optional[bool] = None
    ) -> bool:
        """Efektif = global .env AND per-channel GUI. Global false = paksa off."""
        if global_proactive_enabled is False:
            return False
        settings = self.get(channel_id)
        return bool(settings.enabled)

    def initiative_probability(
        self,
        channel_id: Any,
        talkativeness: Optional[str] = None,
        value: Optional[int] = None,
    ) -> float:
        """Probabilitas kesempatan inisiatif (0.0-1.0) berdasarkan talkativeness."""
        settings = self.get(channel_id)
        t = talkativeness if talkativeness is not None else settings.talkativeness
        if t == "custom" and value is not None:
            return max(0.0, min(1.0, float(value) / 100.0))
        if t == "custom" and settings.talkativeness_value is not None:
            return max(0.0, min(1.0, float(settings.talkativeness_value) / 100.0))
        return TALKATIVENESS_PROBABILITY.get(
            t, TALKATIVENESS_PROBABILITY["balanced"]
        )

    def scene_event_chance(
        self, channel_id: Any, frequency: Optional[str] = None
    ) -> float:
        """Peluang event adegan acak berdasarkan scene event frequency."""
        settings = self.get(channel_id)
        f = frequency if frequency is not None else settings.scene_event_frequency
        return SCENE_EVENT_FREQUENCY_CHANCE.get(
            f, SCENE_EVENT_FREQUENCY_CHANCE["occasional"]
        )

    def apply_to_coordinator(
        self,
        channel_id: Any,
        coordinator: Any,
        settings: Optional[NudgeSettings] = None,
    ) -> None:
        """Terapkan pengaturan Nudge ke instance RPGroupCoordinator (tanpa loop baru)."""
        resolved = settings if settings is not None else self.get(channel_id)
        apply_settings_to_coordinator(resolved, coordinator)
