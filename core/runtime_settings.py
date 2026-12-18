from __future__ import annotations

import json
from pathlib import Path

from core.config import HISTORY_DIR, VN_ENABLED_DEFAULT

# Disimpan di folder runtime, bukan di bridge/, agar toggle bertahan antar restart.
SETTINGS_PATH = HISTORY_DIR / "runtime_settings.json"


def _read_settings() -> dict:
    path = Path(SETTINGS_PATH)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def is_vn_enabled() -> bool:
    """Apakah mode tombol Visual Novel aktif (default off)."""
    data = _read_settings()
    value = data.get("vn_enabled")
    if isinstance(value, bool):
        return value
    return bool(VN_ENABLED_DEFAULT)


def set_vn_enabled(enabled: bool) -> bool:
    """Ubah toggle VN global dan simpan ke runtime settings."""
    path = Path(SETTINGS_PATH)
    data = _read_settings()
    data["vn_enabled"] = bool(enabled)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_name(f"{path.name}.tmp")
        temp_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temp_path.replace(path)
    except OSError:
        # Tetap kembalikan nilai baru walau disk gagal ditulis.
        pass
    return bool(enabled)
