from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from tools.runtime_base import (
    check_health,
    check_port_open,
    find_listening_pid,
    run_capture,
)
from tools.runtime_models import (
    STATE_DEGRADED,
    STATE_ERROR,
    STATE_HEALTHY,
    STATE_STARTING,
    STATE_STOPPED,
    STATE_UNKNOWN,
    RUNTIME_DOCKER,
    CommandResult,
    ComponentStatus,
    PreflightResult,
    RuntimeStatus,
)


def parse_compose_ps(output: str) -> dict[str, dict[str, Any]]:
    """Parse output `docker compose ps --format json` menjadi map service -> data."""
    text = (output or "").strip()
    if not text:
        return {}
    items: list[Any] = []
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            items = parsed
        elif isinstance(parsed, dict):
            items = [parsed]
    except ValueError:
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if isinstance(obj, dict):
                items.append(obj)
    result: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        normalized = {str(k).lower(): v for k, v in item.items()}
        service = str(
            normalized.get("service")
            or normalized.get("name")
            or normalized.get("container")
            or ""
        ).strip().lower()
        if service:
            result[service] = normalized
    return result


def _state_from_ps(item: dict[str, Any] | None) -> tuple[str, str]:
    if not item:
        return STATE_STOPPED, ""
    state = str(item.get("state") or "").strip().lower()
    health = str(item.get("health") or "").strip().lower()
    exit_code = item.get("exitcode", item.get("exit_code"))
    detail_parts = []
    name = item.get("name")
    if name:
        detail_parts.append(str(name))
    if health:
        detail_parts.append(f"health={health}")
    if state == "running":
        if health == "unhealthy":
            return STATE_ERROR, " ".join(detail_parts)
        if health == "starting":
            return STATE_STARTING, " ".join(detail_parts)
        return STATE_HEALTHY, " ".join(detail_parts)
    if state in {"restarting"}:
        return STATE_STARTING, " ".join(detail_parts)
    if state in {"exited"}:
        try:
            code = int(exit_code) if exit_code is not None else 0
        except (TypeError, ValueError):
            code = 0
        if code != 0:
            detail_parts.append(f"exit={code}")
        return STATE_STOPPED, " ".join(detail_parts)
    if state in {"dead"}:
        return STATE_ERROR, " ".join(detail_parts)
    if state in {"created", "paused"}:
        return STATE_STOPPED if state == "created" else STATE_DEGRADED, " ".join(detail_parts)
    return STATE_UNKNOWN, " ".join(detail_parts) or state


class DockerRuntime:
    kind = RUNTIME_DOCKER
    label = "Docker"

    SERVICES = ("bridge", "bot")

    def __init__(
        self,
        *,
        project_dir: Path,
        compose_file: Path,
        health_url: str,
        health_token: str = "",
        startup_wait_seconds: float = 120.0,
        docker_exe: str | None = None,
        compose_command: list[str] | None = None,
        health_checker: Callable[[str, str, float], tuple[bool, str, dict[str, Any]]] | None = None,
        port_checker: Callable[[], bool] | None = None,
    ) -> None:
        self.project_dir = Path(project_dir)
        self.compose_file = Path(compose_file)
        self.health_url = health_url
        self.health_token = health_token
        self.startup_wait_seconds = float(startup_wait_seconds)
        self._docker_exe = docker_exe
        self._compose_command = list(compose_command) if compose_command else None
        self._health_checker = health_checker or (
            lambda url, token, timeout: check_health(url, token, timeout=timeout)
        )
        self._port_checker = port_checker or check_port_open
        self._health_cache: tuple[float, bool, str] = (0.0, False, "belum dicek")
        self._health_ttl = 2.0

    # ------------------------------------------------------------------ CLI

    def _docker_path(self) -> str | None:
        if self._docker_exe:
            resolved = shutil.which(self._docker_exe) or (
                self._docker_exe if Path(self._docker_exe).exists() else None
            )
            if resolved:
                return resolved
        return shutil.which("docker")

    def _resolve_compose(self) -> tuple[list[str] | None, str]:
        if self._compose_command:
            return list(self._compose_command), ""
        docker = self._docker_path()
        if not docker:
            return None, "docker CLI tidak ditemukan di PATH"
        self._docker_exe = docker
        try:
            probe = run_capture([docker, "compose", "version"], timeout=10)
            if probe.returncode == 0:
                self._compose_command = [docker, "compose"]
                return list(self._compose_command), ""
        except (OSError, subprocess.TimeoutExpired):
            pass
        legacy = shutil.which("docker-compose")
        if legacy:
            try:
                probe = run_capture([legacy, "version"], timeout=10)
                if probe.returncode == 0:
                    self._compose_command = [legacy]
                    return list(self._compose_command), ""
            except (OSError, subprocess.TimeoutExpired):
                pass
        return None, "Docker Compose (plugin `docker compose` atau `docker-compose`) tidak tersedia"

    def _prefix(self) -> tuple[list[str] | None, str]:
        base, error = self._resolve_compose()
        if not base:
            return None, error
        return base + ["-f", str(self.compose_file)], ""

    def _compose(
        self, args: list[str], *, timeout: float = 60.0
    ) -> tuple[subprocess.CompletedProcess[str] | None, str]:
        if args and args[0] == "down":
            return None, "Perintah `down` tidak diizinkan dari Runtime Manager"
        if "-v" in args or "--volumes" in args:
            return None, "Opsi penghapus volume tidak diizinkan"
        prefix, error = self._prefix()
        if not prefix:
            return None, error
        if not self.compose_file.exists():
            return None, f"File compose tidak ditemukan: {self.compose_file}"
        try:
            result = run_capture(
                prefix + args,
                cwd=self.project_dir,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return None, f"Perintah Docker timeout setelah {timeout:g} detik"
        except OSError as exc:
            return None, f"Gagal menjalankan Docker: {exc}"
        return result, ""

    @staticmethod
    def _short_output(text: str, limit: int = 300) -> str:
        clean = " ".join((text or "").split())
        return clean[:limit]

    def _docker_info(self) -> tuple[bool, str]:
        docker = self._docker_path()
        if not docker:
            return False, "docker CLI tidak ditemukan di PATH"
        try:
            result = run_capture([docker, "info"], timeout=10)
        except subprocess.TimeoutExpired:
            return False, "Docker daemon tidak merespons (timeout)"
        except OSError as exc:
            return False, f"Docker tidak dapat dijalankan: {exc}"
        if result.returncode != 0:
            detail = self._short_output(result.stderr or result.stdout) or "docker info gagal"
            return False, detail
        return True, "Docker daemon aktif"

    # ------------------------------------------------------------------ preflight

    def preflight(self, *, port_managed_by_other: bool = False) -> PreflightResult:
        result = PreflightResult()
        prefix, compose_error = self._prefix()
        result.add(
            "Docker Compose",
            bool(prefix),
            "tersedia" if prefix else compose_error,
            fix_hint="Instal Docker Desktop / Docker Compose",
        )
        if not prefix:
            result.add(
                "Docker daemon",
                False,
                "tidak dicek karena Docker CLI tidak tersedia",
            )
            return result
        result.add(
            "docker-compose.yml",
            self.compose_file.exists(),
            str(self.compose_file),
        )
        ok, detail = self._docker_info()
        result.add(
            "Docker daemon",
            ok,
            detail,
            fix_hint="Jalankan Docker Desktop lalu coba lagi",
        )
        if ok and self.compose_file.exists():
            config_proc, config_error = self._compose(["config", "-q"], timeout=15)
            if config_error:
                result.add("Compose config", False, config_error)
            else:
                assert config_proc is not None
                if config_proc.returncode != 0:
                    detail = self._short_output(config_proc.stderr or config_proc.stdout)
                    result.add(
                        "Compose config",
                        False,
                        detail or "konfigurasi compose tidak valid",
                        fix_hint="Periksa docker-compose.yml dan .env",
                    )
                else:
                    result.add("Compose config", True, "valid")
        if not (self.project_dir / ".env").exists():
            result.add(
                ".env bot",
                False,
                "tidak ditemukan",
                severity="warning",
                fix_hint="Token Discord mungkin belum diatur",
            )
        if not (self.project_dir / "bridge" / ".env").exists():
            result.add(
                "bridge/.env",
                False,
                "tidak ditemukan",
                severity="warning",
                fix_hint="Konfigurasi bridge memakai default",
            )
        if ok and config_proc_available(result):
            if self._port_checker():
                if self._service_running("bridge") or port_managed_by_other:
                    detail = (
                        "dipakai container bridge project ini"
                        if self._service_running("bridge")
                        else "akan dibebaskan saat runtime lama dihentikan"
                    )
                    result.add("Port 8000", True, detail)
                else:
                    pid = find_listening_pid(8000)
                    detail = "Port 8000 sudah dipakai proses lain"
                    if pid:
                        detail += f" (PID {pid})"
                    result.add(
                        "Port 8000",
                        False,
                        detail,
                        fix_hint="Hentikan proses tersebut atau gunakan mode Native",
                    )
            else:
                result.add("Port 8000", True, "bebas")
        return result

    def _service_running(self, service: str) -> bool:
        proc, error = self._compose(["ps", "-q", service], timeout=15)
        if error or proc is None or proc.returncode != 0:
            return False
        return bool((proc.stdout or "").strip())

    # ------------------------------------------------------------------ detection

    def detect_state(self) -> tuple[bool, bool, str]:
        """Kembalikan (docker_available, has_running_container, detail)."""
        prefix, compose_error = self._resolve_compose()
        if not prefix:
            return False, False, compose_error
        ok, detail = self._docker_info()
        if not ok:
            return False, False, detail
        proc, error = self._compose(["ps", "--format", "json"], timeout=15)
        if error or proc is None or proc.returncode != 0:
            return True, False, error or "gagal membaca status container"
        services = parse_compose_ps(proc.stdout or "")
        running = False
        for item in services.values():
            state = str(item.get("state") or "").strip().lower()
            health = str(item.get("health") or "").strip().lower()
            if state == "running" or state == "restarting":
                running = True
                break
            if health in {"starting", "unhealthy"}:
                running = True
                break
        return True, running, "Docker daemon aktif" if ok else detail

    # ------------------------------------------------------------------ start/stop

    def start(self) -> CommandResult:
        proc, error = self._compose(["up", "-d", "--build"], timeout=900)
        if error:
            return CommandResult.failure(error)
        assert proc is not None
        if proc.returncode != 0:
            detail = self._short_output(proc.stderr or proc.stdout)
            return CommandResult.failure(
                "docker compose up gagal" + (f": {detail}" if detail else "")
            )
        healthy = False
        deadline = time.monotonic() + self.startup_wait_seconds
        detail = ""
        while time.monotonic() < deadline:
            healthy, detail, _data = self._health_checker(
                self.health_url, self.health_token, 2.5
            )
            if healthy:
                break
            time.sleep(2.0)
        if healthy:
            message = "Runtime Docker berjalan dan bridge sehat"
        else:
            message = (
                f"Runtime Docker dimulai, tetapi bridge belum sehat setelah "
                f"{self.startup_wait_seconds:g} detik ({detail})"
            )
        return CommandResult.success(
            message,
            healthy=healthy,
            health_detail=detail,
        )

    def stop(self, graceful: bool = True) -> CommandResult:
        # Hanya `stop`: container/volume/data tetap ada dan aman.
        proc, error = self._compose(["stop"], timeout=90)
        if error:
            return CommandResult.failure(error)
        assert proc is not None
        if proc.returncode != 0:
            detail = self._short_output(proc.stderr or proc.stdout)
            return CommandResult.failure(
                "docker compose stop gagal" + (f": {detail}" if detail else "")
            )
        return CommandResult.success("Runtime Docker dihentikan (container dihentikan, volume aman)")

    def restart(self, service: str) -> CommandResult:
        key = str(service).strip().lower()
        if key not in self.SERVICES:
            return CommandResult.failure(f"service tidak dikenal: {service}")
        proc, error = self._compose(["restart", key], timeout=60)
        if error:
            return CommandResult.failure(error)
        assert proc is not None
        if proc.returncode != 0:
            detail = self._short_output(proc.stderr or proc.stdout)
            return CommandResult.failure(
                f"docker compose restart {key} gagal" + (f": {detail}" if detail else "")
            )
        return CommandResult.success(f"Service {key} direstart")

    # ------------------------------------------------------------------ logs

    def logs(self, component: str | int = "bridge", tail: int = 200) -> str:
        if isinstance(component, int):
            service = "bridge" if component == 0 else "bot" if component == 1 else ""
        else:
            key = str(component).strip().lower()
            if key in {"bridge", "api", "api server", "0"}:
                service = "bridge"
            elif key in {"bot", "discord", "bot discord", "1"}:
                service = "bot"
            else:
                service = ""
        if not service:
            return f"[ERROR] komponen tidak dikenal: {component}"
        proc, error = self._compose(
            ["logs", "--no-color", "--tail", str(max(1, int(tail))), service],
            timeout=20,
        )
        if error:
            return f"[ERROR] {error}"
        assert proc is not None
        output = proc.stdout or ""
        if proc.returncode != 0:
            err = self._short_output(proc.stderr or output)
            return f"[ERROR] docker compose logs gagal: {err}"
        return output

    # ------------------------------------------------------------------ status

    def _ps_services(self) -> tuple[dict[str, dict[str, Any]], str]:
        proc, error = self._compose(["ps", "--format", "json"], timeout=15)
        if error:
            return {}, error
        assert proc is not None
        if proc.returncode != 0:
            return {}, self._short_output(proc.stderr or proc.stdout) or "docker compose ps gagal"
        return parse_compose_ps(proc.stdout or ""), ""

    def _health_status(self, bridge_state: str) -> tuple[bool, str]:
        now = time.monotonic()
        cached_at, ok, detail = self._health_cache
        if now - cached_at < self._health_ttl:
            return ok, detail
        if bridge_state not in {STATE_HEALTHY, STATE_STARTING, STATE_DEGRADED} and not self._port_checker():
            self._health_cache = (now, False, "bridge tidak berjalan")
            return False, "bridge tidak berjalan"
        ok, detail, _data = self._health_checker(
            self.health_url, self.health_token, 2.5
        )
        self._health_cache = (now, ok, detail)
        return ok, detail

    def status(self) -> RuntimeStatus:
        services, error = self._ps_services()
        components: list[ComponentStatus] = []
        for service in self.SERVICES:
            item = services.get(service)
            state, detail = _state_from_ps(item)
            if error and not item:
                state = STATE_ERROR
                detail = error
            container_id = None
            if item:
                container_id = item.get("id") or item.get("name")
            components.append(
                ComponentStatus(
                    name=service,
                    label="API Server" if service == "bridge" else "Bot Discord",
                    state=state,
                    detail=detail or ("compose tidak tersedia" if not self._compose_command else ""),
                    container_id=str(container_id) if container_id else None,
                    source="docker",
                )
            )
        bridge_state = components[0].state
        health_ok, health_detail = self._health_status(bridge_state)
        states = [c.state for c in components]
        if error and not services:
            overall = STATE_ERROR
        elif states == [STATE_HEALTHY, STATE_HEALTHY]:
            overall = STATE_HEALTHY
        elif STATE_STARTING in states:
            overall = STATE_STARTING
        elif all(s == STATE_STOPPED for s in states):
            overall = STATE_STOPPED
        elif any(s == STATE_HEALTHY for s in states):
            overall = STATE_DEGRADED
        elif any(s == STATE_ERROR for s in states):
            overall = STATE_ERROR
        else:
            overall = STATE_UNKNOWN
        return RuntimeStatus(
            kind=self.kind,
            overall=overall,
            components=components,
            health_ok=health_ok,
            health_detail=health_detail,
            warnings=[error] if error and services else [],
        )


def config_proc_available(result: PreflightResult) -> bool:
    """Apakah pemeriksaan Compose config lolos (helper internal preflight)."""
    for check in result.checks:
        if check.name == "Compose config" and check.ok:
            return True
    return False
