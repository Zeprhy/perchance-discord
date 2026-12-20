from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from core.config import HISTORY_DIR, RP_DIALOGUE_LENGTH_DEFAULT, VN_ENABLED_DEFAULT

# Disimpan di folder runtime, bukan di bridge/, agar toggle bertahan antar restart.
SETTINGS_PATH = HISTORY_DIR / "runtime_settings.json"

logger = logging.getLogger(__name__)

_THREAD_LOCK = threading.RLock()
_LOCK_TIMEOUT_SECONDS = 5.0
_LOCK_POLL_SECONDS = 0.02


class RuntimeSettingsError(RuntimeError):
    """Kesalahan persistensi runtime settings."""


class SettingsReadError(RuntimeSettingsError):
    """runtime_settings.json ada tetapi tidak dapat dibaca dengan aman."""


class SettingsWriteError(RuntimeSettingsError):
    """runtime_settings.json gagal ditulis secara atomik."""


class SettingsLockError(RuntimeSettingsError):
    """Lock lintas proses untuk runtime_settings.json tidak didapat."""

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

LANGUAGES = ("id", "en", "jp")
LANGUAGE_ALIASES = {
    "id": "id",
    "indonesia": "id",
    "indonesian": "id",
    "bahasa": "id",
    "bahasa indonesia": "id",
    "en": "en",
    "english": "en",
    "inggris": "en",
    "jp": "jp",
    "japanese": "jp",
    "jepang": "jp",
    "日本語": "jp",
}
LANGUAGE_LABELS = {
    "id": "Bahasa Indonesia",
    "en": "English",
    "jp": "日本語 (Japanese)",
}
LANGUAGE_INSTRUCTIONS = {
    "id": (
        "[Language Rules - CRITICAL]\n"
        "- ALWAYS respond in natural, conversational Indonesian (Bahasa Indonesia).\n"
        "- Do NOT use English or other languages unless it is a common loanword/term "
        "in casual Indonesian.\n"
        "- Match the character's speech style naturally into Indonesian "
        "(casual, formal, tsundere, etc.)."
    ),
    "en": (
        "[Language Rules - CRITICAL]\n"
        "- ALWAYS respond in natural, conversational English.\n"
        "- Do NOT switch to Indonesian or other languages unless the user explicitly asks.\n"
        "- Match the character's speech style naturally into English "
        "(casual, formal, tsundere, etc.)."
    ),
    "jp": (
        "[Language Rules - CRITICAL]\n"
        "- ALWAYS respond in natural, conversational Japanese (日本語).\n"
        "- Do NOT switch to Indonesian or English unless the user explicitly asks.\n"
        "- Match the character's speech style naturally into Japanese "
        "(casual, formal, tsundere, etc.)."
    ),
}


def _quarantine_corrupt(path: Path) -> bool:
    """Pindahkan file settings rusak ke backup unik, tanpa menghapus datanya."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(
        f"{path.name}.corrupt.{stamp}.{uuid.uuid4().hex[:8]}"
    )
    try:
        path.replace(backup)
        logger.warning("[SETTINGS] File settings rusak dipindahkan ke %s", backup)
        return True
    except FileNotFoundError:
        return True
    except OSError as exc:
        logger.warning(
            "[SETTINGS] Gagal memindahkan file settings rusak %s: %s", path, exc
        )
        return False


def _read_settings(*, strict: bool = False) -> dict[str, Any]:
    path = Path(SETTINGS_PATH)
    with _THREAD_LOCK:
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except ValueError:
            if not _quarantine_corrupt(path) and strict:
                raise SettingsReadError(
                    f"File settings rusak dan tidak dapat dibackup: {path}"
                )
            return {}
        except OSError as exc:
            logger.warning("[SETTINGS] Gagal membaca %s: %s", path, exc)
            if strict:
                raise SettingsReadError(
                    f"Gagal membaca runtime settings: {exc}"
                ) from exc
            return {}
        if not isinstance(data, dict):
            if not _quarantine_corrupt(path) and strict:
                raise SettingsReadError(
                    f"Format settings bukan objek JSON dan tidak dapat dibackup: {path}"
                )
            return {}
        return data


def _lock_timeout() -> float:
    return max(0.0, float(_LOCK_TIMEOUT_SECONDS))


def _acquire_file_lock(handle, lock_path: Path) -> None:
    deadline = time.monotonic() + _lock_timeout()
    if os.name == "nt":
        import msvcrt

        try:
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
                os.fsync(handle.fileno())
        except OSError as exc:
            raise SettingsLockError(
                f"Gagal menyiapkan lock runtime settings: {exc}"
            ) from exc
        while True:
            try:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise SettingsLockError(
                        f"Timeout menunggu lock runtime settings: {lock_path}"
                    ) from exc
                time.sleep(_LOCK_POLL_SECONDS)
    else:
        import fcntl

        while True:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise SettingsLockError(
                        f"Timeout menunggu lock runtime settings: {lock_path}"
                    ) from exc
                time.sleep(_LOCK_POLL_SECONDS)


def _release_file_lock(handle) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


@contextmanager
def _settings_file_lock(path: Path) -> Iterator[None]:
    lock_path = path.with_name(f"{path.name}.lock")
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(lock_path, "a+b")
    except OSError as exc:
        raise SettingsLockError(
            f"Gagal membuka lock runtime settings: {exc}"
        ) from exc
    try:
        _acquire_file_lock(handle, lock_path)
        try:
            yield
        finally:
            _release_file_lock(handle)
    finally:
        handle.close()


def _write_settings(data: dict[str, Any]) -> None:
    path = Path(SETTINGS_PATH)
    serialized = json.dumps(data, ensure_ascii=False, indent=2)
    temp_path = path.with_name(
        f".{path.name}.{os.getpid()}.{threading.get_ident()}."
        f"{uuid.uuid4().hex[:8]}.tmp"
    )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(temp_path, "w", encoding="utf-8") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except OSError as exc:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise SettingsWriteError(
            f"Gagal menyimpan runtime settings: {exc}"
        ) from exc


def _update_settings(changes: dict[str, Any]) -> None:
    path = Path(SETTINGS_PATH)
    with _THREAD_LOCK:
        with _settings_file_lock(path):
            data = _read_settings(strict=True)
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


def normalize_language(value: object, default: str = "id") -> str:
    """Normalisasi kode/alias bahasa ke salah satu dari ``LANGUAGES``."""
    text = " ".join(str(value or "").strip().lower().split())
    if text in LANGUAGES:
        return text
    mapped = LANGUAGE_ALIASES.get(text)
    if mapped:
        return mapped
    fallback = " ".join(str(default or "").strip().lower().split())
    if fallback in LANGUAGES:
        return fallback
    return LANGUAGE_ALIASES.get(fallback, "id")


def get_language() -> str:
    """Bahasa balasan karakter yang aktif (default ``id``)."""
    data = _read_settings()
    return normalize_language(data.get("language"))


def set_language(value: object) -> str:
    """Simpan pilihan bahasa balasan global; mengembalikan kode tervalidasi."""
    normalized = normalize_language(value)
    _update_settings({"language": normalized})
    return normalized


def language_instruction(value: object = None) -> str:
    """Instruksi prompt aturan bahasa yang dipilih."""
    language = get_language() if value is None else normalize_language(value)
    return LANGUAGE_INSTRUCTIONS[language]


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
