from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from typing import Callable

from core.runtime_settings import (
    RUNTIME_MODES,
    get_runtime_mode,
    normalize_runtime_mode,
    set_runtime_mode,
)
from tools.runtime_base import check_port_open, find_listening_pid
from tools.runtime_docker import DockerRuntime
from tools.runtime_models import (
    STATE_DEGRADED,
    STATE_ERROR,
    STATE_HEALTHY,
    STATE_STARTING,
    STATE_STOPPED,
    RUNTIME_DOCKER,
    RUNTIME_NATIVE,
    CommandResult,
    ComponentStatus,
    DetectionReport,
    PreflightResult,
    RuntimeStatus,
)
from tools.runtime_native import NativeRuntime

_RUNNING_STATES = {STATE_HEALTHY, STATE_STARTING, STATE_DEGRADED}


class RuntimeManager:
    """Control-plane runtime: Native (proses Python) atau Docker Compose."""

    def __init__(
        self,
        *,
        base_dir: Path,
        bridge_dir: Path,
        health_url: str,
        health_token: str = "",
        python_exe: str | None = None,
        bridge_startup_wait: float = 90.0,
        docker_startup_wait: float = 120.0,
        compose_file: Path | None = None,
        native_pid_file: Path | None = None,
        native_runtime: NativeRuntime | None = None,
        docker_runtime: DockerRuntime | None = None,
        mode_getter: Callable[[], str] | None = None,
        mode_setter: Callable[[object], str] | None = None,
        port_checker: Callable[[], bool] | None = None,
        stop_poll_interval: float = 0.5,
        stop_verify_timeout: float = 15.0,
    ) -> None:
        self.base_dir = Path(base_dir)
        self.bridge_dir = Path(bridge_dir)
        self._mode_getter = mode_getter or get_runtime_mode
        self._mode_setter = mode_setter or set_runtime_mode
        self._port_checker = port_checker or check_port_open
        self._stop_poll_interval = float(stop_poll_interval)
        self._stop_verify_timeout = float(stop_verify_timeout)
        self._op_lock = threading.Lock()
        self._last_active_kind: str | None = None

        self.native = native_runtime or NativeRuntime(
            python_exe=python_exe or sys.executable,
            base_dir=self.base_dir,
            bridge_dir=self.bridge_dir,
            health_url=health_url,
            health_token=health_token,
            startup_wait_seconds=bridge_startup_wait,
            pid_file=native_pid_file,
            port_checker=self._port_checker,
        )
        self.docker = docker_runtime or DockerRuntime(
            project_dir=self.base_dir,
            compose_file=compose_file or self.base_dir / "docker-compose.yml",
            health_url=health_url,
            health_token=health_token,
            startup_wait_seconds=docker_startup_wait,
            port_checker=self._port_checker,
        )

    # ------------------------------------------------------------------ helpers

    def current_mode(self) -> str:
        return normalize_runtime_mode(self._mode_getter())

    def selected_mode(self) -> str:
        """Mode yang tersimpan/terpilih di settings (bukan status runtime berjalan)."""
        return self.current_mode()

    def save_mode(self, kind: str) -> str:
        return self._mode_setter(normalize_runtime_mode(kind))

    def is_busy(self) -> bool:
        return self._op_lock.locked()

    def active_runtime_kind(self) -> str | None:
        """Runtime yang terakhir terdeteksi/diketahui aktif (bukan mode tersimpan)."""
        return self._last_active_kind

    def last_active_kind(self) -> str | None:
        return self.active_runtime_kind()

    def display_kind(self) -> str:
        return self._last_active_kind or self.current_mode()

    def _runtime(self, kind: str):
        return self.native if kind == RUNTIME_NATIVE else self.docker

    def _is_runtime_running(self, kind: str) -> bool:
        if kind == RUNTIME_NATIVE:
            return bool(self.native.detect_state()[0])
        return bool(self.docker.detect_state()[1])

    # ------------------------------------------------------------------ detection

    def detect(self) -> DetectionReport:
        with self._op_lock:
            return self._detect_unlocked()

    def _detect_unlocked(self) -> DetectionReport:
        stale_warnings = self.native.cleanup_stale_pid_entries()
        native_running, native_warnings = self.native.detect_state()
        docker_available, docker_running, docker_detail = self.docker.detect_state()

        warnings: list[str] = []
        warnings.extend(stale_warnings)
        for warning in native_warnings:
            if docker_running and "Port 8000 sudah terbuka oleh proses lain" in warning:
                continue
            warnings.append(warning)
        if docker_available is False and self.current_mode() == RUNTIME_DOCKER:
            warnings.append(f"Docker tidak tersedia: {docker_detail}")

        port_open = self._port_checker()
        port_owner = ""
        if port_open:
            pid = find_listening_pid(8000)
            port_owner = f"PID {pid}" if pid else "proses lain"

        conflicts: list[str] = []
        if native_running and docker_running:
            conflicts.append("Proses native dan container Docker terdeteksi aktif bersamaan")
        if port_open and not native_running and not docker_running:
            conflicts.append(
                f"Port 8000 sudah dipakai {port_owner} di luar runtime yang dikelola GUI"
            )

        active_kind: str | None = None
        if native_running and not docker_running:
            active_kind = RUNTIME_NATIVE
        elif docker_running and not native_running:
            active_kind = RUNTIME_DOCKER
        self._last_active_kind = active_kind
        return DetectionReport(
            native_running=native_running,
            docker_available=docker_available,
            docker_running=docker_running,
            active_kind=active_kind,
            port_8000_owner=port_owner,
            conflicts=conflicts,
            warnings=warnings,
            docker_detail=docker_detail,
        )

    # ------------------------------------------------------------------ preflight

    def preflight(self, kind: str | None = None) -> PreflightResult:
        mode = normalize_runtime_mode(kind or self.current_mode())
        with self._op_lock:
            detection = self._detect_unlocked()
            return self._preflight_with_detection(mode, detection)

    def _preflight_with_detection(
        self, mode: str, detection: DetectionReport
    ) -> PreflightResult:
        if mode == RUNTIME_NATIVE:
            runtime = self.native
            other_active = detection.docker_running
            target_running = detection.native_running
        else:
            runtime = self.docker
            other_active = detection.native_running
            target_running = detection.docker_running
        result = runtime.preflight(port_managed_by_other=other_active)

        if detection.native_running and detection.docker_running:
            result.add(
                "Konflik runtime",
                False,
                "Native dan Docker aktif bersamaan",
                severity="warning",
                fix_hint="Apply & Restart akan menghentikan keduanya sebelum mulai",
            )
        if target_running:
            result.add(
                "Runtime target",
                False,
                f"{runtime.label} sudah berjalan",
                severity="warning",
                fix_hint="Apply & Restart akan me-restart runtime",
            )
        if detection.conflicts:
            for conflict in detection.conflicts:
                if "Port 8000" in conflict and not other_active:
                    # Runtime preflight sudah melaporkan detail port; hindari duplikat.
                    continue
                result.add(
                    "Konflik runtime",
                    False,
                    conflict,
                    severity="warning",
                    fix_hint="Gunakan Apply & Restart untuk menghentikan runtime lama",
                )
        return result

    # ------------------------------------------------------------------ operations

    def start_runtime(self, kind: str | None = None) -> CommandResult:
        target = normalize_runtime_mode(kind or self.current_mode())
        with self._op_lock:
            detection = self._detect_unlocked()
            if target == RUNTIME_NATIVE:
                other_running = detection.docker_running
                already_running = detection.native_running
            else:
                other_running = detection.native_running
                already_running = detection.docker_running
            if other_running:
                other_label = "Docker" if target == RUNTIME_NATIVE else "Native"
                return CommandResult.failure(
                    f"Runtime {other_label} masih aktif. Hentikan dulu atau gunakan Apply & Restart."
                )
            if already_running:
                self._last_active_kind = target
                try:
                    saved = self.save_mode(target)
                except Exception as exc:
                    return CommandResult.failure(
                        f"Runtime {self._runtime(target).label} sudah berjalan, "
                        f"tetapi mode gagal disimpan: {exc}",
                        already_running=True,
                        mode_saved=False,
                    )
                return CommandResult.success(
                    f"Runtime {self._runtime(target).label} sudah berjalan",
                    already_running=True,
                    mode=saved,
                )
            preflight = self._preflight_with_detection(target, detection)
            if not preflight.ok:
                detail = "\n".join(c.as_text() for c in preflight.errors)
                return CommandResult.failure(f"Preflight gagal:\n{detail}")
            runtime = self._runtime(target)
            result = runtime.start()
            if result.ok:
                self._last_active_kind = target
                try:
                    saved = self.save_mode(target)
                except Exception as exc:
                    return CommandResult.failure(
                        f"{runtime.label} berjalan, tetapi mode gagal disimpan: {exc}",
                        running=True,
                        mode_saved=False,
                        **result.data,
                    )
                return CommandResult(
                    ok=True,
                    message=result.message,
                    data={**result.data, "mode": saved},
                )
            return result

    def _acquire_op_lock(self, wait_timeout: float | None) -> bool:
        if wait_timeout is None:
            return self._op_lock.acquire()
        try:
            timeout = max(0.0, float(wait_timeout))
        except (TypeError, ValueError):
            timeout = 0.0
        return self._op_lock.acquire(timeout=timeout)

    def stop_runtime(
        self, kind: str | None = None, *, wait_timeout: float | None = None
    ) -> CommandResult:
        if not self._acquire_op_lock(wait_timeout):
            return CommandResult.failure(
                "Operasi runtime masih berjalan; runtime belum dihentikan."
            )
        try:
            detection = self._detect_unlocked()
            if kind is None:
                targets: list[str] = []
                if detection.native_running:
                    targets.append(RUNTIME_NATIVE)
                if detection.docker_running:
                    targets.append(RUNTIME_DOCKER)
                if not targets:
                    self._last_active_kind = None
                    return CommandResult.success("Tidak ada runtime yang berjalan")
            else:
                targets = [normalize_runtime_mode(kind)]

            messages: list[str] = []
            errors: list[str] = []
            for target in targets:
                if target == RUNTIME_DOCKER and detection.docker_available is False:
                    errors.append(f"Docker tidak tersedia: {detection.docker_detail}")
                    continue
                runtime = self._runtime(target)
                result = runtime.stop()
                if result.ok:
                    messages.append(result.message)
                else:
                    errors.append(result.message)
            if errors:
                return CommandResult.failure("; ".join(errors), stopped=messages)
            if kind is None or self._last_active_kind in targets:
                self._last_active_kind = None
            return CommandResult.success("; ".join(messages) or "Runtime dihentikan")
        finally:
            self._op_lock.release()

    def stop_all(self, *, wait_timeout: float | None = None) -> CommandResult:
        return self.stop_runtime(None, wait_timeout=wait_timeout)

    def _wait_for_safe_start(self) -> tuple[bool, DetectionReport]:
        deadline = time.monotonic() + max(self._stop_verify_timeout, 0.0)
        while True:
            report = self._detect_unlocked()
            if (
                not report.native_running
                and not report.docker_running
                and not report.conflicts
            ):
                return True, report
            if time.monotonic() >= deadline:
                return False, report
            time.sleep(self._stop_poll_interval)

    def apply_and_restart(self, kind: str | None = None) -> CommandResult:
        target = normalize_runtime_mode(kind or self.current_mode())
        with self._op_lock:
            detection = self._detect_unlocked()
            preflight = self._preflight_with_detection(target, detection)
            if not preflight.ok:
                detail = "\n".join(c.as_text() for c in preflight.errors)
                return CommandResult.failure(f"Preflight gagal:\n{detail}")

            previous_kind: str | None = None
            if detection.native_running and detection.docker_running:
                persisted = normalize_runtime_mode(self._mode_getter())
                previous_kind = persisted
            elif detection.native_running:
                previous_kind = RUNTIME_NATIVE
            elif detection.docker_running:
                previous_kind = RUNTIME_DOCKER

            stop_errors: list[str] = []
            if detection.native_running:
                result = self.native.stop()
                if not result.ok:
                    stop_errors.append(result.message)
                elif not self._wait_until_stopped(RUNTIME_NATIVE):
                    stop_errors.append("Runtime Native masih berjalan setelah stop")
            if detection.docker_running:
                result = self.docker.stop()
                if not result.ok:
                    stop_errors.append(result.message)
                elif not self._wait_until_stopped(RUNTIME_DOCKER):
                    stop_errors.append("Container Docker masih berjalan setelah stop")

            if stop_errors:
                return CommandResult.failure(
                    "Gagal menghentikan runtime lama: "
                    + "; ".join(stop_errors)
                    + " Runtime target tidak dijalankan."
                )

            safe, report = self._wait_for_safe_start()
            if not safe:
                if report.native_running or report.docker_running:
                    detail = "runtime lama masih terdeteksi berjalan"
                else:
                    detail = "; ".join(report.conflicts) or "kondisi runtime belum aman"
                return CommandResult.failure(
                    "Runtime lama sudah dihentikan, tetapi kondisi belum aman: "
                    + detail
                    + ". Runtime target tidak dijalankan."
                )

            runtime = self._runtime(target)
            start_result = runtime.start()
            if not start_result.ok:
                rollback_msg = self._rollback_start(previous_kind, target)
                return CommandResult.failure(
                    f"Gagal memulai {runtime.label}: {start_result.message}.{rollback_msg}",
                    rollback=bool(previous_kind and previous_kind != target),
                    **start_result.data,
                )
            self._last_active_kind = target
            try:
                saved_mode = self.save_mode(target)
            except Exception as exc:
                return CommandResult.failure(
                    f"{runtime.label} berjalan, tetapi mode gagal disimpan: {exc}",
                    running=True,
                    mode_saved=False,
                    **start_result.data,
                )
            return CommandResult.success(
                f"{runtime.label}: {start_result.message}",
                mode=saved_mode,
                **start_result.data,
            )

    def _rollback_start(self, previous_kind: str | None, target: str) -> str:
        if target != previous_kind and self._is_runtime_running(target):
            self._last_active_kind = target
            target_label = self._runtime(target).label
            return f" Rollback dibatalkan: {target_label} masih berjalan."
        if not previous_kind or previous_kind == target:
            self._last_active_kind = (
                target if self._is_runtime_running(target) else None
            )
            return ""
        prev_runtime = self._runtime(previous_kind)
        result = prev_runtime.start()
        if result.ok:
            self._last_active_kind = previous_kind
            return f" Rollback ke {prev_runtime.label}: {result.message}"
        self._last_active_kind = None
        return f" Rollback ke {prev_runtime.label} gagal: {result.message}"

    def _wait_until_stopped(self, kind: str) -> bool:
        deadline = time.monotonic() + self._stop_verify_timeout
        while True:
            if not self._is_runtime_running(kind):
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(self._stop_poll_interval)

    # ------------------------------------------------------------------ monitoring

    def status(self, kind: str | None = None) -> RuntimeStatus:
        mode = normalize_runtime_mode(kind) if kind else self.display_kind()
        return self._runtime(mode).status()

    def logs(self, component: str | int = "bridge", kind: str | None = None, tail: int = 300) -> str:
        mode = normalize_runtime_mode(kind) if kind else self.display_kind()
        return self._runtime(mode).logs(component, tail=tail)

    def restart_component(self, component: str | int) -> CommandResult:
        key = str(component).strip().lower()
        if key in {"bridge", "api", "api server", "0"}:
            name, idx, service = "bridge", 0, "bridge"
        elif key in {"bot", "discord", "bot discord", "1"}:
            name, idx, service = "bot", 1, "bot"
        else:
            return CommandResult.failure(f"Komponen tidak dikenal: {component}")
        with self._op_lock:
            if self.native.is_running(idx):
                return self.native.restart_component(idx)
            available, running, detail = self.docker.detect_state()
            if not available:
                message = f"Komponen {name} tidak berjalan"
                if detail:
                    message += f" (Docker tidak tersedia: {detail})"
                return CommandResult.failure(message)
            if not running:
                return CommandResult.failure(f"Komponen {name} tidak berjalan")
            return self.docker.restart(service)

    def poll(self) -> list[tuple[str, str]]:
        return self.native.poll()

    def drain_events(self) -> list[tuple[str, str]]:
        return self.native.drain_events()

    def drain_native_lines(self, max_per_component: int = 200) -> dict[int, list[str]]:
        return self.native.drain_lines(max_per_component)
