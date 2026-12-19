from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.config import HISTORY_DIR, RP_DIALOGUE_LENGTH_DEFAULT, VN_ENABLED_DEFAULT

# Disimpan di folder runtime, bukan di bridge/, agar toggle bertahan antar restart.
SETTINGS_PATH = HISTORY_DIR / "runtime_settings.json"

DIALOGUE_LENGTHS = ("short", "medium", "long")
RUNTIME_MODES = ("native", "docker")
RUNTIME_MODE_LABELS = {
    "native": "Native",
    "docker": "Docker",
}
DEFAULT_RUNTIME_MODE = "native"
DIALOGUE_LENGTH_LABELS = {
    "short": "Pendek",
    "medium": "Sedang",
    "long": "Panjang",
}
DIALOGUE_LENGTH_INSTRUCTIONS = {
    "short": (
        "[PANJANG DIALOG: PENDEK] Balas 1-2 bagian saja (sekitar 30-70 kata): "
        "satu aksi/ekspresi dan satu dialog pendek. Jangan bertele-tele."
    ),
    "medium": (
        "[PANJANG DIALOG: SEDANG] Balas 3-5 bagian (sekitar 90-180 kata): "
        "aksi/ekspresi yang jelas dan 2-3 dialog pendek. Jangan mengisi dengan filler. "
        "Jika ada instruksi mode khusus yang meminta lebih singkat, ikuti instruksi itu."
    ),
    "long": (
        "[PANJANG DIALOG: PANJANG] Balas 5-8 bagian (sekitar 180-320 kata): "
        "kembangkan aksi, dialog, dan reaksi emosional. Tetap padat dan jangan mengulang. "
        "Jika ada instruksi mode khusus yang meminta lebih singkat, ikuti instruksi itu."
    ),
}


def _read_settings() -> dict[str, Any]:
    path = Path(SETTINGS_PATH)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_settings(data: dict[str, Any]) -> None:
    path = Path(SETTINGS_PATH)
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


def _update_settings(changes: dict[str, Any]) -> None:
    data = _read_settings()
    data.update(changes)
    _write_settings(data)


def is_vn_enabled() -> bool:
    """Apakah mode tombol Visual Novel aktif (default off)."""
    data = _read_settings()
    value = data.get("vn_enabled")
    if isinstance(value, bool):
        return value
    return bool(VN_ENABLED_DEFAULT)


def set_vn_enabled(enabled: bool) -> bool:
    """Ubah toggle VN global dan simpan ke runtime settings."""
    _update_settings({"vn_enabled": bool(enabled)})
    return bool(enabled)


def normalize_dialogue_length(
    value: object, default: str = RP_DIALOGUE_LENGTH_DEFAULT
) -> str:
    text = str(value or "").strip().lower()
    if text in DIALOGUE_LENGTHS:
        return text
    fallback = str(default or "").strip().lower()
    return fallback if fallback in DIALOGUE_LENGTHS else "medium"


def get_dialogue_length() -> str:
    """Panjang dialog RP yang dipakai bot (default dari environment)."""
    data = _read_settings()
    return normalize_dialogue_length(
        data.get("dialogue_length"), default=RP_DIALOGUE_LENGTH_DEFAULT
    )


def set_dialogue_length(value: object) -> str:
    """Simpan pilihan panjang dialog dari GUI; mengembalikan nilai tervalidasi."""
    normalized = normalize_dialogue_length(value)
    _update_settings({"dialogue_length": normalized})
    return normalized


def dialogue_length_instruction(value: object = None) -> str:
    """Instruksi prompt untuk panjang dialog yang dipilih."""
    length = get_dialogue_length() if value is None else normalize_dialogue_length(value)
    return DIALOGUE_LENGTH_INSTRUCTIONS[length]


def normalize_runtime_mode(
    value: object, default: str = DEFAULT_RUNTIME_MODE
) -> str:
    text = str(value or "").strip().lower()
    if text in RUNTIME_MODES:
        return text
    fallback = str(default or "").strip().lower()
    return fallback if fallback in RUNTIME_MODES else DEFAULT_RUNTIME_MODE


def get_runtime_mode() -> str:
    """Mode runtime GUI yang terakhir dipilih (default native)."""
    data = _read_settings()
    return normalize_runtime_mode(data.get("runtime_mode"))


def set_runtime_mode(value: object) -> str:
    """Simpan pilihan runtime GUI; mengembalikan nilai tervalidasi."""
    normalized = normalize_runtime_mode(value)
    _update_settings({"runtime_mode": normalized})
    return normalized
