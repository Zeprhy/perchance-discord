from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from tools.runtime_base import (
    check_health,
    check_port_open,
    find_listening_pid,
    no_window_flags,
)
from tools.runtime_models import (
    STATE_BRIDGE_UNAVAILABLE,
    STATE_CRASHED,
    STATE_DEGRADED,
    STATE_ERROR,
    STATE_HEALTHY,
    STATE_RECOVERY,
    STATE_STARTING,
    STATE_STOPPED,
    STATE_UNKNOWN,
    RUNTIME_NATIVE,
    CommandResult,
    ComponentStatus,
    PreflightResult,
    RuntimeStatus,
)

MAX_LOG_LINES = 1500
MAX_QUEUED_LINES = 5000


def _pid_signature(component: str) -> str:
    """Penanda cmdline yang diharapkan untuk membuktikan ownership PID."""
    if component == "bridge":
        return "perchance_chat_api.main:app"
    if component == "bot":
        return "-u main.py"
    return ""


def is_pid_alive(pid: int) -> bool:
    """Cek apakah PID masih hidup tanpa mengirim sinyal (aman di Windows)."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return code.value == STILL_ACTIVE
            return True
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _process_commandline(pid: int) -> str:
    if pid <= 0:
        return ""
    if os.name == "nt":
        try:
            result = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    (
                        f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}' "
                        "-ErrorAction SilentlyContinue).CommandLine"
                    ),
                ],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=no_window_flags(),
            )
            return result.stdout.strip()
        except Exception:
            return ""
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(
            "utf-8", errors="replace"
        )
    except OSError:
        return ""


class NativeRuntime:
    kind = RUNTIME_NATIVE
    label = "Native"

    def __init__(
        self,
        *,
        python_exe: str,
        base_dir: Path,
        bridge_dir: Path,
        health_url: str,
        health_token: str = "",
        startup_wait_seconds: float = 90.0,
        pid_file: Path | None = None,
        health_checker: Callable[[str, str, float], tuple[bool, str, dict[str, Any]]] | None = None,
        port_checker: Callable[[], bool] | None = None,
    ) -> None:
        self.python_exe = python_exe
        self.base_dir = Path(base_dir)
        self.bridge_dir = Path(bridge_dir)
        self.health_url = health_url
        self.health_token = health_token
        self.startup_wait_seconds = float(startup_wait_seconds)
        self.pid_file = Path(pid_file) if pid_file else self.base_dir / "history" / "runtime_native_pids.json"
        self._health_checker = health_checker or (
            lambda url, token, timeout: check_health(url, token, timeout=timeout)
        )
        self._port_checker = port_checker or check_port_open

        self.configs: list[dict[str, Any]] = [
            {
                "name": "bridge",
                "label": "CMD 1 (Perchance API)",
                "status_key": "API Server",
                "ready_markers": ("Application startup complete", "Uvicorn running on"),
                "cwd": self.bridge_dir,
                "cmd": [
                    self.python_exe,
                    "-u",
                    "-m",
                    "uvicorn",
                    "perchance_chat_api.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8000",
                ],
            },
            {
                "name": "bot",
                "label": "CMD 2 (Bot Discord)",
                "status_key": "Bot Discord",
                "ready_markers": ("[AKTIF]", "online sebagai"),
                "cwd": self.base_dir,
                "cmd": [self.python_exe, "-u", "main.py"],
            },
        ]
        self.procs: list[subprocess.Popen[str] | None] = [None, None]
        self.queues: list[queue.Queue[str]] = [
            queue.Queue(maxsize=MAX_QUEUED_LINES),
            queue.Queue(maxsize=MAX_QUEUED_LINES),
        ]
        self.log_buffers: list[list[str]] = [[], []]
        self.states: list[str] = [STATE_STOPPED, STATE_STOPPED]
        self.restart_counts: list[int] = [0, 0]
        self.last_restart: list[float] = [0.0, 0.0]
        self._last_exit_code: list[int | None] = [None, None]
        self._pending_start_at: list[float | None] = [None, None]
        self._exit_handled: list[bool] = [True, True]
        self._events: list[tuple[str, str]] = []
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._allow_auto_restart = False
        self._generation = 0
        self._startup_cancel: threading.Event | None = None
        self._startup_thread: threading.Thread | None = None
        self._health_cache: tuple[float, bool, str] = (0.0, False, "belum dicek")
        self._health_ttl = 2.0

    # ------------------------------------------------------------------ helpers

    def _idx(self, component: str | int) -> int:
        if isinstance(component, int):
            if component in (0, 1):
                return component
            raise ValueError(f"komponen tidak dikenal: {component}")
        key = str(component).strip().lower()
        if key in {"bridge", "api", "api server", "0"}:
            return 0
        if key in {"bot", "discord", "bot discord", "1"}:
            return 1
        raise ValueError(f"komponen tidak dikenal: {component}")

    def _add_event(self, level: str, message: str) -> None:
        with self._lock:
            self._events.append((level, message))

    def drain_events(self) -> list[tuple[str, str]]:
        with self._lock:
            events = list(self._events)
            self._events.clear()
            return events

    def _read_pid_records(self) -> dict[str, dict[str, Any]]:
        path = self.pid_file
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        records: dict[str, dict[str, Any]] = {}
        source = data.get("entries")
        if isinstance(source, dict):
            for key, value in source.items():
                record = self._normalize_pid_record(value)
                if record is not None:
                    records[str(key)] = record
            return records
        # Backward compatibility: format lama {"bridge": 123, "bot": 456}.
        for key, value in data.items():
            record = self._normalize_pid_record(value)
            if record is not None:
                records[str(key)] = record
        return records

    @staticmethod
    def _normalize_pid_record(value: Any) -> dict[str, Any] | None:
        if isinstance(value, int) and value > 0:
            return {"pid": value, "signature": ""}
        if isinstance(value, str) and value.isdigit() and int(value) > 0:
            return {"pid": int(value), "signature": ""}
        if isinstance(value, dict):
            raw_pid = value.get("pid")
            pid: int | None = None
            if isinstance(raw_pid, int) and raw_pid > 0:
                pid = raw_pid
            elif isinstance(raw_pid, str) and raw_pid.isdigit() and int(raw_pid) > 0:
                pid = int(raw_pid)
            if pid is None:
                return None
            signature = value.get("signature")
            return {
                "pid": pid,
                "signature": str(signature) if isinstance(signature, str) else "",
            }
        return None

    def _read_pid_file(self) -> dict[str, int]:
        return {
            name: int(record["pid"])
            for name, record in self._read_pid_records().items()
        }

    def _write_pid_file(self, entries: dict[str, int]) -> None:
        payload = {
            "version": 2,
            "entries": {
                str(name): {
                    "pid": int(pid),
                    "signature": _pid_signature(str(name)),
                }
                for name, pid in entries.items()
                if int(pid) > 0
            },
        }
        try:
            self.pid_file.parent.mkdir(parents=True, exist_ok=True)
            temp = self.pid_file.with_name(
                f".{self.pid_file.name}.{os.getpid()}.{threading.get_ident()}."
                f"{uuid.uuid4().hex[:8]}.tmp"
            )
            try:
                temp.write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                os.replace(temp, self.pid_file)
            finally:
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass
        except OSError:
            pass

    def _save_pid_file(self) -> None:
        entries: dict[str, int] = {}
        for idx, proc in enumerate(self.procs):
            if proc is not None and proc.poll() is None:
                entries[self.configs[idx]["name"]] = int(proc.pid)
        if entries:
            self._write_pid_file(entries)
        else:
            self._clear_pid_file()

    def _clear_pid_file(self) -> None:
        try:
            self.pid_file.unlink(missing_ok=True)
        except OSError:
            pass

    # ------------------------------------------------------------------ preflight

    def preflight(self, *, port_managed_by_other: bool = False) -> PreflightResult:
        result = PreflightResult()
        python_path = Path(self.python_exe) if self.python_exe else None
        python_exists = bool(
            python_path is not None
            and (python_path.exists() or shutil.which(self.python_exe))
        )
        result.add(
            "Python",
            python_exists,
            self.python_exe or "(tidak ditemukan)",
            fix_hint="Set BOT_PYTHON_EXE atau instal Python",
        )
        result.add(
            "main.py bot",
            (self.base_dir / "main.py").exists(),
            str(self.base_dir / "main.py"),
        )
        bridge_pkg = self.bridge_dir / "perchance_chat_api"
        result.add(
            "Paket bridge",
            bridge_pkg.exists() or (bridge_pkg / "main.py").exists(),
            str(bridge_pkg),
        )

        if not (self.base_dir / ".env").exists():
            result.add(
                ".env bot",
                False,
                "tidak ditemukan",
                severity="warning",
                fix_hint="Token Discord mungkin belum diatur",
            )
        if not (self.bridge_dir / ".env").exists():
            result.add(
                "bridge/.env",
                False,
                "tidak ditemukan",
                severity="warning",
                fix_hint="Konfigurasi bridge memakai default",
            )

        if self._port_checker():
            if self._managed_alive(0) or port_managed_by_other:
                detail = (
                    "dipakai bridge yang dikelola GUI"
                    if self._managed_alive(0)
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
                    fix_hint="Hentikan proses lama atau gunakan mode Docker",
                )
        else:
            result.add("Port 8000", True, "bebas")
        return result

    # ------------------------------------------------------------------ detection

    def cleanup_stale_pid_entries(self) -> list[str]:
        warnings: list[str] = []
        records = self._read_pid_records()
        if not records:
            return warnings
        kept: dict[str, int] = {}
        for name, record in records.items():
            pid = int(record["pid"])
            if is_pid_alive(pid):
                # Tetap simpan PID hidup walau ownership belum terbukti:
                # stop() tidak akan membunuhnya, tetapi entri tidak hilang
                # hanya karena pembacaan command line gagal sementara.
                kept[name] = pid
            else:
                warnings.append(f"PID basi dibersihkan: {name}={pid}")
        if set(kept) != set(records):
            if kept:
                self._write_pid_file(kept)
            else:
                self._clear_pid_file()
        return warnings

    def detect_state(self) -> tuple[bool, list[str]]:
        """Kembalikan (native_running, warnings) termasuk deteksi PID basi/orphan."""
        warnings: list[str] = []
        running = any(self._managed_alive(idx) for idx in (0, 1))
        managed_pids = {
            int(proc.pid) for proc in self.procs if proc is not None and proc.poll() is None
        }
        for name, record in self._read_pid_records().items():
            pid = int(record["pid"])
            if pid in managed_pids:
                continue
            if not is_pid_alive(pid):
                warnings.append(f"PID basi ditemukan: {name}={pid}")
            elif self._is_expected_pid_record(name, record):
                running = True
                warnings.append(
                    f"Proses native {name} PID {pid} berjalan di luar GUI (orphan dikenali)"
                )
            else:
                warnings.append(
                    f"PID {name}={pid} bukan proses native yang dikenali; diabaikan"
                )
        if self._port_checker() and not self._managed_alive(0):
            warnings.append("Port 8000 sudah terbuka oleh proses lain")
        return running, warnings

    def _is_expected_native_process(self, pid: int, component: str) -> bool:
        cmdline = _process_commandline(pid).lower()
        if not cmdline:
            return False
        if component == "bridge":
            return (
                "perchance_chat_api.main:app" in cmdline
                and "uvicorn" in cmdline
                and "8000" in cmdline
            )
        if component == "bot":
            return (
                "-u main.py" in cmdline
                and "python" in cmdline
                and "monitor" not in cmdline
            )
        return False

    def _is_expected_pid_record(self, component: str, record: dict[str, Any]) -> bool:
        pid = int(record.get("pid") or 0)
        if pid <= 0:
            return False
        signature = str(record.get("signature") or "").strip().lower()
        expected_signature = _pid_signature(component).lower()
        if signature and expected_signature and signature != expected_signature:
            return False
        return self._is_expected_native_process(pid, component)

    def _recognized_orphans(self) -> dict[str, int]:
        managed_pids = {
            int(proc.pid) for proc in self.procs if proc is not None and proc.poll() is None
        }
        orphans: dict[str, int] = {}
        for name, record in self._read_pid_records().items():
            pid = int(record["pid"])
            if pid in managed_pids:
                continue
            if not is_pid_alive(pid):
                continue
            if self._is_expected_pid_record(name, record):
                orphans[name] = pid
        return orphans

    # ------------------------------------------------------------------ process

    def _managed_alive(self, idx: int) -> bool:
        proc = self.procs[idx]
        return proc is not None and proc.poll() is None

    def is_running(self, component: str | int | None = None) -> bool:
        if component is None:
            return any(self._managed_alive(idx) for idx in (0, 1))
        return self._managed_alive(self._idx(component))

    def _put_queue_line(self, idx: int, line: str) -> None:
        q = self.queues[idx]
        try:
            q.put_nowait(line)
            return
        except queue.Full:
            pass
        # Buang baris tertua agar antrean log tidak tumbuh tanpa batas bila
        # GUI/monitor tidak sempat menguras log.
        try:
            q.get_nowait()
        except queue.Empty:
            pass
        try:
            q.put_nowait(line)
        except queue.Full:
            pass

    def _reader_thread(self, proc: subprocess.Popen[str], idx: int) -> None:
        try:
            if proc.stdout is not None:
                for line in proc.stdout:
                    self._put_queue_line(idx, line)
        except Exception:
            pass
        finally:
            try:
                if proc.stdout is not None:
                    proc.stdout.close()
            except Exception:
                pass

    def _creation_flags(self) -> int:
        if os.name != "nt":
            return 0
        return getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )

    def start_component(self, idx: int) -> CommandResult:
        with self._lock:
            if self._stop_event.is_set():
                return CommandResult.failure("Runtime sedang dihentikan")
            current = self.procs[idx]
            if current is not None and current.poll() is None:
                return CommandResult.success("Komponen sudah berjalan", already_running=True, pid=current.pid)
            cfg = self.configs[idx]
            child_env = os.environ.copy()
            child_env["PYTHONUNBUFFERED"] = "1"
            try:
                proc = subprocess.Popen(
                    cfg["cmd"],
                    cwd=str(cfg.get("cwd", self.base_dir)),
                    env=child_env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=self._creation_flags(),
                )
            except Exception as exc:
                self.procs[idx] = None
                self.states[idx] = STATE_ERROR
                self._put_queue_line(idx, f"[ERROR STARTUP] {type(exc).__name__}: {exc}\n")
                self._exit_handled[idx] = False
                events = self._handle_exit(idx, None)
                self._events.extend(events)
                return CommandResult.failure(f"Gagal memulai {cfg['name']}: {exc}")

            self.procs[idx] = proc
            self._exit_handled[idx] = False
            self._pending_start_at[idx] = None
            self._last_exit_code[idx] = None
            self.states[idx] = STATE_STARTING
            self._health_cache = (0.0, False, "belum dicek")
            threading.Thread(
                target=self._reader_thread, args=(proc, idx), daemon=True
            ).start()
            self._save_pid_file()
            return CommandResult.success(
                f"{cfg['name']} dimulai", pid=proc.pid, component=cfg["name"]
            )

    def _kill_process(self, proc: subprocess.Popen[str]) -> None:
        pid = int(proc.pid)
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(pid)],
                    capture_output=True,
                    timeout=5,
                    creationflags=no_window_flags(),
                )
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        else:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        try:
            proc.wait(timeout=2)
        except Exception:
            pass
        try:
            if proc.stdout is not None:
                proc.stdout.close()
        except Exception:
            pass

    def stop_component(self, idx: int) -> CommandResult:
        with self._lock:
            proc = self.procs[idx]
            self._exit_handled[idx] = True
            self._pending_start_at[idx] = None
            self.states[idx] = STATE_STOPPED
            if proc is not None and proc.poll() is None:
                self._kill_process(proc)
            self.procs[idx] = None
            self._save_pid_file()
            return CommandResult.success(f"{self.configs[idx]['name']} dihentikan")

    def _handle_exit(self, idx: int, code: int | None) -> list[tuple[str, str]]:
        events: list[tuple[str, str]] = []
        if self._exit_handled[idx]:
            return events
        self._exit_handled[idx] = True
        self._pending_start_at[idx] = None
        self.procs[idx] = None
        self._last_exit_code[idx] = code
        self._save_pid_file()
        name = self.configs[idx]["name"]
        events.append(("warning", f"[CMD{idx + 1}] {name} berhenti (exit code={code})"))
        if self._stop_event.is_set():
            self.states[idx] = STATE_STOPPED
            return events
        if not self._allow_auto_restart:
            # code None = proses gagal di-spawn; code lain = crash tanpa recovery.
            self.states[idx] = STATE_ERROR if code is None else STATE_CRASHED
            return events
        now = time.monotonic()
        if now - self.last_restart[idx] > 300:
            self.restart_counts[idx] = 0
        if self.restart_counts[idx] >= 3:
            self.states[idx] = STATE_CRASHED
            events.append(
                ("error", f"[CMD{idx + 1}] batas auto-restart tercapai.")
            )
            return events
        delay_seconds = (3, 10, 30)[self.restart_counts[idx]]
        self.restart_counts[idx] += 1
        self.last_restart[idx] = now
        self._pending_start_at[idx] = now + delay_seconds
        self.states[idx] = STATE_RECOVERY
        events.append(
            (
                "info",
                f"[CMD{idx + 1}] auto-restart dalam {delay_seconds} detik",
            )
        )
        return events

    def poll(self) -> list[tuple[str, str]]:
        events: list[tuple[str, str]] = []
        with self._lock:
            now = time.monotonic()
            for idx in (0, 1):
                proc = self.procs[idx]
                if proc is not None and proc.poll() is not None:
                    if not self._exit_handled[idx]:
                        events.extend(self._handle_exit(idx, proc.returncode))
                due = self._pending_start_at[idx]
                if due is not None and now >= due:
                    self._pending_start_at[idx] = None
                    if not self._stop_event.is_set() and self.procs[idx] is None:
                        events.append(("info", f"[CMD{idx + 1}] auto-restart"))
                        res = self.start_component(idx)
                        if not res.ok:
                            events.append(("error", res.message))
        for level, message in events:
            self._events.append((level, message))
        return events

    def restart_component(self, idx: int, delay: float = 0.8) -> CommandResult:
        with self._lock:
            proc = self.procs[idx]
            self._exit_handled[idx] = True
            self._pending_start_at[idx] = None
            if proc is not None and proc.poll() is None:
                self._kill_process(proc)
            self.procs[idx] = None
            self.states[idx] = STATE_STOPPED
            self.restart_counts[idx] = 0
            self.last_restart[idx] = 0.0
            self._save_pid_file()
            self._stop_event.clear()
            self._allow_auto_restart = True
            self._pending_start_at[idx] = time.monotonic() + delay
            self._add_event("info", f"[CMD{idx + 1}] restart manual")
            return CommandResult.success(f"restart {self.configs[idx]['name']} dijadwalkan")

    # ------------------------------------------------------------------ public API

    def start(self) -> CommandResult:
        with self._lock:
            self._generation += 1
            generation = self._generation
            self._stop_event.clear()
            self._allow_auto_restart = False
            self._pending_start_at = [None, None]
            self.restart_counts = [0, 0]
            self.last_restart = [0.0, 0.0]
            result = self.start_component(0)
            if not result.ok:
                return result
            self._allow_auto_restart = True
            threading.Thread(
                target=self._wait_health_then_bot,
                args=(generation,),
                daemon=True,
            ).start()
            return CommandResult.success(
                "Bridge dimulai; menunggu health lalu menjalankan bot",
                pid=result.data.get("pid"),
            )

    def _wait_health_then_bot(self, generation: int | None = None) -> None:
        def stale() -> bool:
            return generation is not None and generation != self._generation

        deadline = time.monotonic() + self.startup_wait_seconds
        healthy = False
        while time.monotonic() < deadline and not self._stop_event.is_set() and not stale():
            ok, _detail, _data = self._health_checker(
                self.health_url, self.health_token, 2.5
            )
            if self._stop_event.is_set() or stale():
                return
            if ok:
                healthy = True
                break
            time.sleep(1.0)
        if self._stop_event.is_set() or stale():
            return
        if healthy:
            self._add_event("info", "[STARTUP] bridge sehat, menjalankan bot Discord.")
        else:
            self._add_event(
                "warning",
                f"[STARTUP] bridge belum sehat setelah {self.startup_wait_seconds:g}s, bot tetap dijalankan.",
            )
        with self._lock:
            if self._stop_event.is_set() or stale():
                return
            if self._allow_auto_restart and not self._managed_alive(1):
                res = self.start_component(1)
                if not res.ok:
                    self._add_event("error", res.message)

    def stop(self, graceful: bool = True) -> CommandResult:
        with self._lock:
            self._generation += 1
            self._stop_event.set()
            self._allow_auto_restart = False
            stopped: list[str] = []
            prior_records = self._read_pid_records()
            managed_pids = {
                int(proc.pid) for proc in self.procs if proc is not None
            }
            for idx in (0, 1):
                if self.procs[idx] is not None:
                    self.stop_component(idx)
                    stopped.append(self.configs[idx]["name"])
            for name, record in prior_records.items():
                pid = int(record["pid"])
                if pid in managed_pids:
                    continue
                if not is_pid_alive(pid):
                    continue
                if self._is_expected_pid_record(name, record):
                    self._kill_pid_tree(pid)
                    stopped.append(f"{name}(orphan)")
                else:
                    self._add_event(
                        "warning",
                        f"PID {name}={pid} bukan proses native yang dikenali; tidak dihentikan.",
                    )
            self._clear_pid_file()
            for idx in (0, 1):
                self._pending_start_at[idx] = None
                self.procs[idx] = None
                self.states[idx] = STATE_STOPPED
                self._exit_handled[idx] = True
            message = "Runtime native dihentikan"
            if stopped:
                message += f" ({', '.join(stopped)})"
            return CommandResult.success(message)

    def _kill_pid_tree(self, pid: int) -> None:
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(pid)],
                    capture_output=True,
                    timeout=5,
                    creationflags=no_window_flags(),
                )
            except Exception:
                pass
        else:
            try:
                os.kill(pid, 15)
            except OSError:
                pass

    # ------------------------------------------------------------------ logs

    def drain_lines(self, max_per_component: int = 200) -> dict[int, list[str]]:
        result: dict[int, list[str]] = {}
        with self._lock:
            for idx in (0, 1):
                lines: list[str] = []
                q = self.queues[idx]
                for _ in range(max_per_component):
                    try:
                        line = q.get_nowait()
                    except queue.Empty:
                        break
                    self._inspect_line_for_ready(idx, line)
                    lines.append(line)
                if lines:
                    buf = self.log_buffers[idx]
                    buf.extend(lines)
                    if len(buf) > MAX_LOG_LINES:
                        del buf[: len(buf) - MAX_LOG_LINES]
                    result[idx] = lines
                else:
                    # Ambil sisa buffer dari sesi sebelumnya? Tidak; cukup new lines.
                    pass
        return result

    def _inspect_line_for_ready(self, idx: int, line: str) -> None:
        if self.states[idx] == STATE_HEALTHY:
            return
        markers = self.configs[idx].get("ready_markers", ())
        if any(marker in line for marker in markers):
            if self._managed_alive(idx):
                self.states[idx] = STATE_HEALTHY

    def logs(self, component: str | int = "bridge", tail: int = 200) -> str:
        idx = self._idx(component)
        with self._lock:
            buffer = self.log_buffers[idx]
            return "".join(buffer[-max(1, int(tail)):])

    # ------------------------------------------------------------------ status

    def _health_status(self) -> tuple[bool, str]:
        now = time.monotonic()
        cached_at, ok, detail = self._health_cache
        if now - cached_at < self._health_ttl:
            return ok, detail
        if (
            not self._managed_alive(0)
            and not self._port_checker()
            and "bridge" not in self._recognized_orphans()
        ):
            self._health_cache = (now, False, "bridge tidak berjalan")
            return False, "bridge tidak berjalan"
        ok, detail, _data = self._health_checker(
            self.health_url, self.health_token, 2.5
        )
        self._health_cache = (now, ok, detail)
        return ok, detail

    def status(self) -> RuntimeStatus:
        components: list[ComponentStatus] = []
        with self._lock:
            orphans = self._recognized_orphans()
            for idx in (0, 1):
                cfg = self.configs[idx]
                proc = self.procs[idx]
                if proc is not None and proc.poll() is None:
                    state = STATE_HEALTHY if self.states[idx] == STATE_HEALTHY else STATE_STARTING
                    detail = f"PID {proc.pid}"
                    pid: int | None = proc.pid
                else:
                    state = self.states[idx]
                    if state == STATE_HEALTHY:
                        state = STATE_ERROR
                    detail = ""
                    pid = None
                    orphan_pid = orphans.get(cfg["name"])
                    if orphan_pid is not None:
                        state = STATE_DEGRADED
                        detail = f"PID {orphan_pid} (orphan dikenali, di luar GUI)"
                        pid = orphan_pid
                components.append(
                    ComponentStatus(
                        name=cfg["name"],
                        label=cfg["status_key"],
                        state=state,
                        detail=detail,
                        pid=pid,
                        source="native",
                    )
                )
            states = [c.state for c in components]
        health_ok, health_detail = self._health_status()
        if states == [STATE_HEALTHY, STATE_HEALTHY]:
            overall = STATE_HEALTHY
        elif STATE_STARTING in states or STATE_RECOVERY in states:
            # recovery = auto-restart terjadwal; statusnya menyerupai starting.
            overall = STATE_STARTING
        elif states[0] in (STATE_CRASHED, STATE_ERROR) and states[1] == STATE_HEALTHY:
            # Bot Discord online tetapi bridge mati/crash.
            overall = STATE_BRIDGE_UNAVAILABLE
        elif any(s in (STATE_HEALTHY, STATE_ERROR, STATE_CRASHED) for s in states) and all(
            s in (STATE_HEALTHY, STATE_ERROR, STATE_CRASHED, STATE_STOPPED) for s in states
        ):
            overall = STATE_DEGRADED if any(s == STATE_HEALTHY for s in states) else STATE_ERROR
        elif any(s == STATE_DEGRADED for s in states):
            overall = STATE_DEGRADED
        elif all(s == STATE_STOPPED for s in states):
            overall = STATE_STOPPED
        else:
            overall = STATE_UNKNOWN
        if health_ok and overall in (STATE_DEGRADED, STATE_ERROR, STATE_BRIDGE_UNAVAILABLE):
            overall = STATE_DEGRADED
        return RuntimeStatus(
            kind=self.kind,
            overall=overall,
            components=components,
            health_ok=health_ok,
            health_detail=health_detail,
        )
