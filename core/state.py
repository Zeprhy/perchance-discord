from __future__ import annotations

import copy
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_STATE: dict[str, Any] = {
    "synced_lore_sigs": [],
    "settings_version": 0,
}


def _default_state() -> dict[str, Any]:
    return copy.deepcopy(DEFAULT_STATE)


class StateStore:
    """Penyimpanan state JSON yang aman terhadap crash dan file korup."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return _default_state()

        try:
            raw = self.path.read_text(encoding="utf-8")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("state bukan object JSON")
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            self._backup_corrupt(exc)
            return _default_state()

        for key, value in DEFAULT_STATE.items():
            data.setdefault(key, value)
        return data

    def save(self, state: dict[str, Any]) -> bool:
        """Simpan state secara atomic. Kembalikan True saat berhasil, False saat gagal."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_name(self.path.name + ".tmp")
        try:
            with open(tmp_path, "w", encoding="utf-8") as handle:
                json.dump(state, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, self.path)
            return True
        except OSError as exc:
            logger.error("[STATE] Gagal menyimpan %s: %s", self.path.name, exc)
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            return False

    def _backup_corrupt(self, exc: Exception) -> None:
        backup = self.path.with_name(f"{self.path.name}.corrupt-{int(time.time())}")
        try:
            if self.path.exists():
                os.replace(self.path, backup)
            logger.warning(
                "[STATE] File state rusak (%s), dipindahkan ke %s",
                exc,
                backup.name,
            )
        except OSError as backup_exc:
            logger.warning("[STATE] Gagal membackup state rusak: %s", backup_exc)
