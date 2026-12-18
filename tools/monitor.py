from __future__ import annotations

import ctypes
import json
import logging
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import traceback
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Optional

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core.config import (  # noqa: E402
    BRIDGE_STARTUP_WAIT_SECONDS as CONFIG_BRIDGE_WAIT_SECONDS,
    LOGS_DIR,
    PERCHANCE_API_URL,
    PERCHANCE_BEARER_TOKEN,
)

BRIDGE_DIR = BASE_DIR / "bridge"
API_BASE = PERCHANCE_API_URL.rstrip("/")
HEALTH_URL = f"{API_BASE}/v1/health"
BRIDGE_STARTUP_WAIT_SECONDS = float(CONFIG_BRIDGE_WAIT_SECONDS)


def resolve_python_exe() -> str:
    candidates = [
        os.environ.get("BOT_PYTHON_EXE"),
        r"C:\SoftwareTambahanGw\Phyton\python.exe",
        str(BASE_DIR / ".venv" / "Scripts" / "python.exe"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    return shutil.which("python") or sys.executable


PY_EXE = resolve_python_exe()

STATE_COLORS = {
    "disconnect": "#dc2626",
    "processed": "#d97706",
    "connected": "#16a34a",
}

CMD_CONFIGS = [
    {
        "label": "CMD 1 (Perchance API)",
        "status_key": "serverconnect",
        "ready_markers": ("Application startup complete", "Uvicorn running on"),
        "cwd": BRIDGE_DIR,
        "cmd": [
            PY_EXE,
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
        "label": "CMD 2 (Bot Discord)",
        "status_key": "character connect",
        "ready_markers": ("[AKTIF]", "online sebagai"),
        "cwd": BASE_DIR,
        "cmd": [PY_EXE, "-u", "main.py"],
    },
]

MAX_LOG_LINES = 1500


def monitor_log_path(now: Optional[datetime] = None) -> Path:
    stamp = (now or datetime.now()).strftime("%Y%m%d")
    return LOGS_DIR / f"monitor-{stamp}.log"


class DailyFileHandler(logging.FileHandler):
    """Tulis ke logs/monitor-YYYYMMDD.log dan berpindah file saat ganti hari."""

    def __init__(self, directory: Path) -> None:
        self._directory = directory
        self._stamp = datetime.now().strftime("%Y%m%d")
        directory.mkdir(parents=True, exist_ok=True)
        super().__init__(str(monitor_log_path()), encoding="utf-8", delay=False)

    def emit(self, record: logging.LogRecord) -> None:
        current = datetime.now().strftime("%Y%m%d")
        if current != self._stamp:
            self.acquire()
            try:
                if current != self._stamp:
                    self._stamp = current
                    if self.stream is not None:
                        self.stream.close()
                        self.stream = None
                    self.baseFilename = str(monitor_log_path())
                    self.stream = self._open()
            finally:
                self.release()
        super().emit(record)


def setup_monitor_logger() -> logging.Logger:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("bot_monitor")
    logger.setLevel(logging.INFO)
    for existing in list(logger.handlers):
        try:
            existing.close()
        except Exception:
            pass
        logger.removeHandler(existing)
    handler = DailyFileHandler(LOGS_DIR)
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S"))
    logger.addHandler(handler)
    logger.propagate = False
    return logger


def build_health_request() -> urllib.request.Request:
    headers = {}
    if PERCHANCE_BEARER_TOKEN:
        headers["Authorization"] = f"Bearer {PERCHANCE_BEARER_TOKEN}"
    return urllib.request.Request(HEALTH_URL, headers=headers)


class BotMonitorGUI:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Bot Monitor")
        self.root.geometry("340x435")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)

        self.logger = setup_monitor_logger()
        self.procs: list[Optional[subprocess.Popen]] = [None, None]
        self.queues: list[queue.Queue[str]] = [queue.Queue(), queue.Queue()]
        self.log_buffers: list[list[str]] = [[], []]
        self.log_windows: dict[int, tk.Toplevel] = {}
        self.log_texts: dict[int, tk.Text] = {}
        self.status_vars: list[tk.StringVar] = []
        self.status_labels: list[tk.Label] = []
        self.states: list[str] = ["processed", "processed"]
        self.restart_counts: list[int] = [0, 0]
        self.last_restart: list[float] = [0.0, 0.0]

        self._closing = False
        self._flush_job: Optional[str] = None
        self._status_job: Optional[str] = None

        status_frame = tk.Frame(root)
        status_frame.pack(pady=(10, 4))

        for cfg in CMD_CONFIGS:
            key = cfg["status_key"]
            var = tk.StringVar(value=f"{key} : processed")
            lbl = tk.Label(
                status_frame,
                textvariable=var,
                font=("Consolas", 9, "bold"),
                fg=STATE_COLORS["processed"],
            )
            lbl.pack(anchor="w")
            self.status_vars.append(var)
            self.status_labels.append(lbl)

        self.health_var = tk.StringVar(value="health : belum dicek")
        self.health_label = tk.Label(
            status_frame,
            textvariable=self.health_var,
            font=("Consolas", 8),
            fg="#475569",
        )
        self.health_label.pack(anchor="w")

        tk.Label(root, text="Kontrol Proses", font=("Segoe UI", 9, "bold")).pack(pady=(6, 4))

        for idx, cfg in enumerate(CMD_CONFIGS):
            tk.Button(
                root,
                text=f"Cek {cfg['label']}",
                width=28,
                command=lambda i=idx, title=cfg["label"]: self.open_cmd_view(i, title),
            ).pack(pady=3)

        tk.Button(
            root,
            text="Cek Server (/v1/health)",
            width=28,
            command=self.check_server_health,
        ).pack(pady=3)

        tk.Button(
            root,
            text="Restart CMD 1 (API)",
            width=28,
            command=lambda: self.restart_manual(0),
        ).pack(pady=3)

        tk.Button(
            root,
            text="Restart CMD 2 (Bot)",
            width=28,
            command=lambda: self.restart_manual(1),
        ).pack(pady=3)

        tk.Button(
            root,
            text="Terminate Semua",
            width=28,
            bg="#b91c1c",
            fg="white",
            command=self.terminate_all,
        ).pack(pady=(10, 6))

        self.root.protocol("WM_DELETE_WINDOW", self.terminate_all)
        self._flush_job = self.root.after(100, self.flush_queues)
        self._status_job = self.root.after(250, self.update_statuses)
        self.root.after(100, self._start_initial)

    # ------------------------------------------------------------------ startup

    def _start_initial(self) -> None:
        self._start_process(0)
        threading.Thread(target=self._wait_health_then_bot, daemon=True).start()

    def _wait_health_then_bot(self) -> None:
        deadline = time.monotonic() + BRIDGE_STARTUP_WAIT_SECONDS
        healthy = False
        while time.monotonic() < deadline and not self._closing:
            if self._health_ok():
                healthy = True
                break
            time.sleep(2)
        if self._closing:
            return
        if healthy:
            self.logger.info("[STARTUP] bridge sehat, menjalankan bot Discord.")
        else:
            self.logger.warning(
                "[STARTUP] bridge belum sehat setelah %ss, bot tetap dijalankan.",
                BRIDGE_STARTUP_WAIT_SECONDS,
            )
        self.root.after(0, lambda: self._start_process(1))

    def _health_ok(self) -> bool:
        try:
            with urllib.request.urlopen(build_health_request(), timeout=2.5) as resp:
                return resp.status == 200
        except Exception:
            return False

    # ------------------------------------------------------------------ process

    def _start_process(self, idx: int) -> None:
        if self._closing:
            return
        current = self.procs[idx]
        if current is not None and current.poll() is None:
            return

        cfg = CMD_CONFIGS[idx]
        child_env = os.environ.copy()
        child_env["PYTHONUNBUFFERED"] = "1"
        creation_flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        try:
            proc = subprocess.Popen(
                cfg["cmd"],
                cwd=str(cfg.get("cwd", BASE_DIR)),
                env=child_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creation_flags,
            )
            self.procs[idx] = proc
            threading.Thread(
                target=self._reader_thread, args=(proc, self.queues[idx]), daemon=True
            ).start()
            self._set_state(idx, "processed")
        except Exception as exc:
            self.procs[idx] = None
            self.queues[idx].put(f"[ERROR STARTUP] {type(exc).__name__}: {exc}\n")
            self._set_state(idx, "disconnect")
            self._handle_exit(idx, None)

    def _reader_thread(self, proc: subprocess.Popen, q: queue.Queue[str]) -> None:
        try:
            if proc.stdout is not None:
                for line in proc.stdout:
                    q.put(line)
        except Exception:
            pass
        finally:
            try:
                if proc.stdout is not None:
                    proc.stdout.close()
            except Exception:
                pass

    @staticmethod
    def _kill_process(proc: subprocess.Popen) -> None:
        try:
            subprocess.Popen(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def restart_manual(self, idx: int) -> None:
        if self._closing:
            return
        proc = self.procs[idx]
        if proc is not None and proc.poll() is None:
            self._kill_process(proc)
        self.procs[idx] = None
        self.restart_counts[idx] = 0
        self.last_restart[idx] = 0.0
        self.logger.info("[CMD%d] restart manual", idx + 1)
        self.root.after(800, lambda i=idx: self._start_process(i))

    # ------------------------------------------------------------------ status

    def _set_state(self, idx: int, state: str) -> None:
        if self._closing:
            return
        self.states[idx] = state
        key = CMD_CONFIGS[idx]["status_key"]
        self.status_vars[idx].set(f"{key} : {state}")
        self.status_labels[idx].config(fg=STATE_COLORS[state])

    def _inspect_line_for_ready(self, idx: int, line: str) -> None:
        if self.states[idx] == "connected":
            return
        markers = CMD_CONFIGS[idx].get("ready_markers", ())
        if any(marker in line for marker in markers):
            self._set_state(idx, "connected")
            if idx == 0:
                self.root.after(500, self.check_server_health)

    def update_statuses(self) -> None:
        if self._closing:
            return

        for idx, proc in enumerate(self.procs):
            if proc is not None and proc.poll() is not None and self.states[idx] != "disconnect":
                self._handle_exit(idx, proc.returncode)

        self._status_job = self.root.after(250, self.update_statuses)

    def _handle_exit(self, idx: int, code: Optional[int]) -> None:
        self.logger.warning("[CMD%d] proses berhenti (exit code=%s)", idx + 1, code)
        self._set_state(idx, "disconnect")
        if self._closing:
            return

        now = time.monotonic()
        if now - self.last_restart[idx] > 300:
            self.restart_counts[idx] = 0
        if self.restart_counts[idx] >= 3:
            self.logger.error("[CMD%d] batas auto-restart tercapai.", idx + 1)
            return

        delay_seconds = (3, 10, 30)[self.restart_counts[idx]]
        self.restart_counts[idx] += 1
        self.last_restart[idx] = now
        self.logger.info("[CMD%d] auto-restart dalam %d detik", idx + 1, delay_seconds)
        self.root.after(
            delay_seconds * 1000, lambda i=idx: self._restart_auto(i)
        )

    def _restart_auto(self, idx: int) -> None:
        if self._closing:
            return
        self.logger.info("[CMD%d] auto-restart", idx + 1)
        self._start_process(idx)

    # ------------------------------------------------------------------ logs

    def open_cmd_view(self, idx: int, title: str) -> None:
        win = self.log_windows.get(idx)
        if win is not None and win.winfo_exists():
            win.deiconify()
            win.lift()
            return

        win = tk.Toplevel(self.root)
        win.title(title)
        win.geometry("680x380")

        txt = tk.Text(
            win, bg="#0f172a", fg="#e2e8f0", insertbackground="white", font=("Consolas", 9)
        )
        txt.pack(fill=tk.BOTH, expand=True)
        if self.log_buffers[idx]:
            txt.insert(tk.END, "".join(self.log_buffers[idx]))
            txt.see(tk.END)
        self.log_windows[idx] = win
        self.log_texts[idx] = txt

    def flush_queues(self) -> None:
        if self._closing:
            return

        for idx, q in enumerate(self.queues):
            lines_to_insert: list[str] = []
            for _ in range(200):
                try:
                    line = q.get_nowait()
                except queue.Empty:
                    break
                self._inspect_line_for_ready(idx, line)
                self.logger.info("[CMD%d] %s", idx + 1, line.rstrip("\n"))
                lines_to_insert.append(line)

            if lines_to_insert:
                buf = self.log_buffers[idx]
                buf.extend(lines_to_insert)
                if len(buf) > MAX_LOG_LINES:
                    del buf[: len(buf) - MAX_LOG_LINES]

                txt = self.log_texts.get(idx)
                if txt is not None and txt.winfo_exists():
                    txt.insert(tk.END, "".join(lines_to_insert))
                    line_count = int(txt.index("end-1c").split(".")[0])
                    if line_count > MAX_LOG_LINES:
                        excess = line_count - MAX_LOG_LINES
                        txt.delete("1.0", f"{excess + 1}.0")
                    txt.see(tk.END)

        self._flush_job = self.root.after(100, self.flush_queues)

    # ------------------------------------------------------------------ health

    def check_server_health(self) -> None:
        self.health_var.set("health : mengecek...")
        self.health_label.config(fg=STATE_COLORS["processed"])
        threading.Thread(target=self._health_worker, daemon=True).start()

    def _health_worker(self) -> None:
        try:
            with urllib.request.urlopen(build_health_request(), timeout=2.5) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                data = json.loads(body) if body else {}
                backend = data.get("backend", {}) if isinstance(data, dict) else {}
                started = backend.get("browser_started")
                verified = backend.get("verified")
                msg = f"health : OK (browser={started}, verified={verified})"
                color = STATE_COLORS["connected"]
        except urllib.error.HTTPError as exc:
            msg = f"health : HTTP {exc.code}"
            color = STATE_COLORS["disconnect"]
        except Exception as exc:
            msg = f"health : FAIL ({type(exc).__name__})"
            color = STATE_COLORS["disconnect"]

        if not self._closing:
            self.root.after(0, lambda m=msg, c=color: self._apply_health_result(m, c))

    def _apply_health_result(self, msg: str, color: str) -> None:
        if self._closing:
            return
        self.health_var.set(msg)
        self.health_label.config(fg=color)

    # ------------------------------------------------------------------ shutdown

    def terminate_all(self) -> None:
        if self._closing:
            return
        self._closing = True
        for job in (self._flush_job, self._status_job):
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except Exception:
                    pass

        for idx in range(len(self.procs)):
            self.states[idx] = "disconnect"
            key = CMD_CONFIGS[idx]["status_key"]
            self.status_vars[idx].set(f"{key} : disconnect")
            self.status_labels[idx].config(fg=STATE_COLORS["disconnect"])

        for proc in self.procs:
            if proc is not None and proc.poll() is None:
                self._kill_process(proc)

        for win in list(self.log_windows.values()):
            try:
                if win is not None and win.winfo_exists():
                    win.destroy()
            except Exception:
                pass

        for handler in list(self.logger.handlers):
            try:
                handler.flush()
                handler.close()
            except Exception:
                pass
            self.logger.removeHandler(handler)

        try:
            self.root.destroy()
        except Exception:
            pass


def main() -> None:
    try:
        app_root = tk.Tk()
        BotMonitorGUI(app_root)
        app_root.mainloop()
    except Exception as exc:
        err_text = traceback.format_exc()
        (BASE_DIR / "monitor_error.log").write_text(err_text, encoding="utf-8")
        ctypes.windll.user32.MessageBoxW(
            0,
            f"Bot Monitor gagal dibuka:\n\n{exc}\n\nDetail tersimpan di monitor_error.log",
            "Bot Monitor Error",
            0x10,
        )


if __name__ == "__main__":
    main()
