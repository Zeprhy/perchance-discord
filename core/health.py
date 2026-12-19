from __future__ import annotations

from typing import Any


def classify_bridge_health(data: Any) -> dict[str, Any]:
    """Normalisasi payload /v1/health tanpa mengubah kontrak respons mentah.

    ``reachable`` berarti bridge menjawab HTTP 200; ``ready`` berarti service
    siap menerima request; ``verified`` adalah status verifikasi backend
    Perchance (browser + user key) yang bisa belum aktif sebelum generate
    pertama sehingga tidak boleh memblokir readiness service.
    """
    if not isinstance(data, dict):
        return {
            "reachable": False,
            "ready": False,
            "verified": False,
            "browser_started": False,
            "state": "unavailable",
            "degraded": False,
            "backend_status": "",
            "detail": "tidak tersedia (bridge tidak dapat dihubungi)",
        }

    backend = data.get("backend") if isinstance(data.get("backend"), dict) else {}
    browser_started = bool(
        data.get("browser_started", backend.get("browser_started", False))
    )
    verified = bool(data.get("verified", backend.get("verified", False)))
    raw_status = str(data.get("status") or "").strip().lower()
    ready_value = data.get("ready")
    if isinstance(ready_value, bool):
        ready = ready_value
    else:
        # Kompatibel dengan bridge lama yang hanya mengirim {"status":"ok"}.
        ready = raw_status in {"", "ok", "ready", "healthy", "degraded"}
    if raw_status in {"error", "failed", "down", "unready", "not_ready"}:
        ready = False
    degraded = raw_status in {"degraded", "starting", "warming", "recovering"}

    if ready:
        state = "degraded" if degraded else "ready"
        detail = f"OK (browser={browser_started}, verified={verified})"
        if degraded:
            detail += f" [status={raw_status}]"
    else:
        state = "not_ready"
        detail = (
            f"belum siap (status={raw_status or 'unknown'}, "
            f"browser={browser_started}, verified={verified})"
        )
    return {
        "reachable": True,
        "ready": ready,
        "verified": verified,
        "browser_started": browser_started,
        "state": state,
        "degraded": bool(ready and degraded),
        "backend_status": raw_status,
        "detail": detail,
    }
