from __future__ import annotations

from typing import Optional

import httpx

from core.bridge_client import BridgeGenerationError


def error_status_code(exc: BaseException) -> Optional[int]:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code
    if isinstance(exc, BridgeGenerationError):
        return exc.status_code
    return None


def bridge_error_detail(exc: BaseException, limit: int = 300) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        try:
            data = exc.response.json()
            if isinstance(data, dict) and data.get("detail"):
                return str(data["detail"]).strip()[:limit]
        except Exception:
            pass
        return (exc.response.text or "").strip()[:limit]
    return str(exc).strip()[:limit]


def bridge_error_message(exc: BaseException) -> str:
    status = error_status_code(exc)
    if status == 404:
        return "*Sesi remote karakter tidak ditemukan. Kirim pesan biasa agar sesi dibuat ulang.*"
    if status == 429:
        return "*(Perchance sedang sibuk/rate limit. Coba lagi beberapa detik.)*"
    if status in (502, 503, 504):
        return "*(Perchance gagal memproses. Coba lagi atau restart Edge/bridge.)*"
    if isinstance(exc, httpx.TimeoutException):
        return "*(Server terlalu lama merespons. Coba lagi.)*"
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
        return "*(Gagal terhubung ke server perchance-chat-api di port 8000.)*"
    return f"*(Gagal memproses: {type(exc).__name__})*"
