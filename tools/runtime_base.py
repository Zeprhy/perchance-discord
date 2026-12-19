from __future__ import annotations

import json
import os
import socket
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Protocol, Sequence

from tools.runtime_models import (
    STATE_UNKNOWN,
    CommandResult,
    ComponentStatus,
    PreflightResult,
    RuntimeStatus,
)


def no_window_flags() -> int:
    """Flag CreateProcess agar CLI tidak memunculkan jendela konsol di Windows."""
    if os.name != "nt":
        return 0
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run_capture(
    args: Sequence[str],
    *,
    cwd: Path | str | None = None,
    timeout: float = 30.0,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Jalankan command CLI tanpa shell dan tangkap stdout/stderr sebagai teks."""
    return subprocess.run(
        list(args),
        cwd=str(cwd) if cwd is not None else None,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=no_window_flags(),
    )


def check_port_open(host: str = "127.0.0.1", port: int = 8000, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def find_listening_pid(port: int = 8000) -> int | None:
    """Cari PID pemilik port TCP LISTENING (Windows netstat; None bila tidak diketahui)."""
    if os.name != "nt":
        return None
    try:
        result = subprocess.run(
            ["netstat", "-ano", "-p", "TCP"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=no_window_flags(),
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    suffix = f":{port}"
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0].upper() != "TCP":
            continue
        local_addr = parts[1]
        state = parts[3].upper()
        if state == "LISTENING" and local_addr.endswith(suffix):
            try:
                return int(parts[4])
            except ValueError:
                continue
    return None


def check_health(
    health_url: str,
    token: str = "",
    *,
    timeout: float = 2.5,
) -> tuple[bool, str, dict[str, Any]]:
    """Cek endpoint /v1/health; kembalikan (ok, detail, payload).

    ``ok`` hanya True bila bridge menjawab HTTP 200 dan menyatakan siap
    (field ``ready`` eksplisit, atau status legacy ok/healthy/degraded).
    ``verified``/``browser_started`` hanya informasi kesiapan backend dan
    tidak memblokir readiness service.
    """
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(health_url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            data = json.loads(body) if body else {}
            if not isinstance(data, dict):
                data = {}
            backend = data.get("backend", {}) if isinstance(data.get("backend"), dict) else {}
            started = data.get("browser_started", backend.get("browser_started"))
            verified = data.get("verified", backend.get("verified"))
            status_text = str(data.get("status") or "").strip().lower()
            ready_value = data.get("ready")
            if isinstance(ready_value, bool):
                ready = ready_value
            else:
                ready = status_text in {"", "ok", "ready", "healthy", "degraded"}
            if status_text in {"error", "failed", "down", "unready", "not_ready"}:
                ready = False
            if resp.status == 200:
                if ready:
                    detail = f"OK (browser={started}, verified={verified})"
                    if status_text in {"degraded", "starting", "warming", "recovering"}:
                        detail += f" [status={status_text}]"
                    return True, detail, data
                return (
                    False,
                    f"belum siap (status={status_text or 'unknown'}, "
                    f"browser={started}, verified={verified})",
                    data,
                )
            return False, f"HTTP {resp.status}", data
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}", {}
    except Exception as exc:
        return False, f"FAIL ({type(exc).__name__})", {}


class Runtime(Protocol):
    """Kontrak runtime yang dipakai GUI/manager."""

    kind: str
    label: str
    health_url: str

    def preflight(self) -> PreflightResult:
        ...

    def status(self) -> RuntimeStatus:
        ...

    def start(self) -> CommandResult:
        ...

    def stop(self, graceful: bool = True) -> CommandResult:
        ...

    def logs(self, component: str, *, tail: int = 200) -> str:
        ...


def base_status(kind: str, label_bridge: str, label_bot: str) -> RuntimeStatus:
    return RuntimeStatus(
        kind=kind,
        overall=STATE_UNKNOWN,
        components=[
            ComponentStatus(name="bridge", label=label_bridge),
            ComponentStatus(name="bot", label=label_bot),
        ],
    )
