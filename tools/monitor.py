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
from core.runtime_settings import (  # noqa: E402
    DIALOGUE_LENGTH_LABELS,
    get_dialogue_length,
    set_dialogue_length,
)
from tools.monitor_theme import (  # noqa: E402
    FONT_FAMILY,
    PALETTE,
    apply_theme,
    make_button,
    make_card,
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
    "disconnect": PALETTE["danger"],
    "processed": PALETTE["warning"],
    "connected": PALETTE["success"],
}

STATE_LABELS = {
    "disconnect": "terputus",
    "processed": "menyala",
    "connected": "terhubung",
}

DIALOGUE_PREVIEWS = {
    "short": '*Seika tersenyum tipis.*\n"Ah, kamu datang."',
    "medium": (
        "*Seika menoleh dari balik meja, lalu tersenyum tipis.*\n"
        '"Ah, kamu datang. Aku baru saja menyeduh teh—mau satu cangkir?"\n'
        "*Ia menggeser kursi di sampingnya.*"
    ),
    "long": (
        "*Seika menoleh dari balik meja, lalu tersenyum tipis saat melihatmu.*\n"
        '"Ah, kamu datang. Aku baru saja menyeduh teh—mau satu cangkir?"\n'
        "*Ia menggeser kursi di sampingnya, lalu menuangkan teh hangat untukmu.*\n"
        '"Aku tidak menyangka kamu akan mampir sepagi ini. Ada yang ingin kau bicarakan?"'
    ),
}


CMD_CONFIGS = [
    {
        "label": "CMD 1 (Perchance API)",
        "status_key": "API Server",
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
        "status_key": "Bot Discord",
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
        self.root.title("Bot Monitor · Perchance RP")
        self.root.geometry("440x600")
        self.root.minsize(420, 560)
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)
        apply_theme(root)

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
        self._roleplay_status_job: Optional[str] = None

        self.dialogue_length_var = tk.StringVar(value=get_dialogue_length())
        self.dialogue_preview_var = tk.StringVar(value="")
        self.roleplay_status_var = tk.StringVar(value="")
        self.length_buttons: dict[str, tk.Button] = {}

        self.page_host = tk.Frame(root, bg=PALETTE["bg"])
        self.page_host.pack(fill=tk.BOTH, expand=True)
        self.page_host.grid_rowconfigure(0, weight=1)
        self.page_host.grid_columnconfigure(0, weight=1)

        self.dashboard_page = self._build_dashboard_page()
        self.roleplay_page = self._build_roleplay_page()
        self.dashboard_page.grid(row=0, column=0, sticky="nsew")
        self.roleplay_page.grid(row=0, column=0, sticky="nsew")
        self.show_dashboard()
        self._refresh_length_chips()

        self.root.protocol("WM_DELETE_WINDOW", self.terminate_all)
        self._flush_job = self.root.after(100, self.flush_queues)
        self._status_job = self.root.after(250, self.update_statuses)
        self.root.after(100, self._start_initial)

    # ------------------------------------------------------------------ layout

    def _build_dashboard_page(self) -> tk.Frame:
        page = tk.Frame(self.page_host, bg=PALETTE["bg"])
        page.grid_columnconfigure(0, weight=1)

        header = tk.Frame(page, bg=PALETTE["bg"])
        header.pack(fill=tk.X, padx=22, pady=(20, 10))
        tk.Label(
            header,
            text="Bot Monitor",
            bg=PALETTE["bg"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 18, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Perchance RP Dashboard",
            bg=PALETTE["bg"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 9),
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        status_card = make_card(page)
        status_card.pack(fill=tk.X, padx=22, pady=(0, 12))
        status_inner = tk.Frame(status_card, bg=PALETTE["surface"])
        status_inner.pack(fill=tk.X, padx=16, pady=14)
        tk.Label(
            status_inner,
            text="Status",
            bg=PALETTE["surface"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(anchor="w", pady=(0, 8))

        for cfg in CMD_CONFIGS:
            key = cfg["status_key"]
            var = tk.StringVar(value=f"● {key} : {STATE_LABELS['processed']}")
            lbl = tk.Label(
                status_inner,
                textvariable=var,
                bg=PALETTE["surface"],
                fg=STATE_COLORS["processed"],
                font=(FONT_FAMILY, 9, "bold"),
                anchor="w",
            )
            lbl.pack(anchor="w", fill=tk.X, pady=2)
            self.status_vars.append(var)
            self.status_labels.append(lbl)

        self.health_var = tk.StringVar(value="Health : belum dicek")
        self.health_label = tk.Label(
            status_inner,
            textvariable=self.health_var,
            bg=PALETTE["surface"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 8),
            anchor="w",
        )
        self.health_label.pack(anchor="w", fill=tk.X, pady=(6, 0))

        role_card = tk.Frame(
            page,
            bg=PALETTE["accent"],
            highlightbackground=PALETTE["accent_hover"],
            highlightthickness=1,
            bd=0,
        )
        role_card.pack(fill=tk.X, padx=22, pady=(0, 16))
        tk.Button(
            role_card,
            text="🎭  Pengaturan Roleplay   ›",
            command=self.show_roleplay_page,
            bg=PALETTE["accent"],
            fg=PALETTE["white"],
            activebackground=PALETTE["accent_hover"],
            activeforeground=PALETTE["white"],
            relief="flat",
            bd=0,
            highlightthickness=0,
            cursor="hand2",
            font=(FONT_FAMILY, 11, "bold"),
            anchor="w",
            padx=16,
            pady=12,
        ).pack(fill=tk.X)
        tk.Label(
            role_card,
            text="Atur panjang dialog, gaya bahasa, dan reaksi grup",
            bg=PALETTE["accent"],
            fg="#FCEFE6",
            font=(FONT_FAMILY, 8),
            anchor="w",
        ).pack(fill=tk.X, padx=18, pady=(0, 12))

        tk.Label(
            page,
            text="Kontrol Proses",
            bg=PALETTE["bg"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(fill=tk.X, padx=24, pady=(0, 6))

        controls = tk.Frame(page, bg=PALETTE["bg"])
        controls.pack(fill=tk.X, padx=22)
        controls.grid_columnconfigure(0, weight=1)
        controls.grid_columnconfigure(1, weight=1)

        make_button(
            controls,
            "Cek Log API",
            lambda: self.open_cmd_view(0, CMD_CONFIGS[0]["label"]),
        ).grid(row=0, column=0, sticky="ew", padx=(0, 4), pady=4)
        make_button(
            controls,
            "Cek Log Bot",
            lambda: self.open_cmd_view(1, CMD_CONFIGS[1]["label"]),
        ).grid(row=0, column=1, sticky="ew", padx=(4, 0), pady=4)
        make_button(
            controls,
            "Cek Health Server",
            self.check_server_health,
        ).grid(row=1, column=0, columnspan=2, sticky="ew", pady=4)
        make_button(
            controls,
            "Restart API",
            lambda: self.restart_manual(0),
        ).grid(row=2, column=0, sticky="ew", padx=(0, 4), pady=4)
        make_button(
            controls,
            "Restart Bot",
            lambda: self.restart_manual(1),
        ).grid(row=2, column=1, sticky="ew", padx=(4, 0), pady=4)
        make_button(
            controls,
            "■  Terminate Semua",
            self.terminate_all,
            variant="danger",
        ).grid(row=3, column=0, columnspan=2, sticky="ew", pady=(10, 6))

        return page

    def _build_roleplay_page(self) -> tk.Frame:
        page = tk.Frame(self.page_host, bg=PALETTE["bg"])
        page.grid_columnconfigure(0, weight=1)

        header = tk.Frame(page, bg=PALETTE["bg"])
        header.pack(fill=tk.X, padx=22, pady=(16, 0))
        make_button(
            header,
            "←  Kembali",
            self.show_dashboard,
            variant="ghost",
            font=(FONT_FAMILY, 9, "bold"),
            padx=8,
            pady=6,
            anchor="w",
        ).pack(anchor="w")

        tk.Label(
            page,
            text="Pengaturan Roleplay",
            bg=PALETTE["bg"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 18, "bold"),
            anchor="w",
        ).pack(fill=tk.X, padx=24, pady=(10, 2))
        tk.Label(
            page,
            text="Atur panjang dan gaya dialog karakter.",
            bg=PALETTE["bg"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 9),
            anchor="w",
        ).pack(fill=tk.X, padx=24, pady=(0, 12))

        card = make_card(page)
        card.pack(fill=tk.X, padx=22, pady=(0, 10))
        inner = tk.Frame(card, bg=PALETTE["surface"])
        inner.pack(fill=tk.X, padx=16, pady=16)

        tk.Label(
            inner,
            text="Panjang Dialog",
            bg=PALETTE["surface"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            inner,
            text="Pilih seberapa detail balasan RP. Perubahan langsung dipakai pada balasan berikutnya.",
            bg=PALETTE["surface"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 8),
            anchor="w",
            justify="left",
            wraplength=340,
        ).pack(anchor="w", fill=tk.X, pady=(2, 10))

        chips = tk.Frame(inner, bg=PALETTE["surface"])
        chips.pack(fill=tk.X)
        for value in ("short", "medium", "long"):
            chip = tk.Button(
                chips,
                text=DIALOGUE_LENGTH_LABELS[value],
                command=lambda v=value: self._select_dialogue_length(v),
                relief="flat",
                bd=0,
                highlightthickness=1,
                cursor="hand2",
                font=(FONT_FAMILY, 9, "bold"),
                padx=10,
                pady=8,
            )
            chip.pack(side=tk.LEFT, expand=True, fill=tk.X, padx=3)
            self.length_buttons[value] = chip

        tk.Label(
            inner,
            text="Contoh hasil",
            bg=PALETTE["surface"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 8, "bold"),
            anchor="w",
        ).pack(anchor="w", fill=tk.X, pady=(14, 4))
        tk.Label(
            inner,
            textvariable=self.dialogue_preview_var,
            bg=PALETTE["surface_alt"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 9),
            justify="left",
            anchor="w",
            wraplength=340,
            padx=12,
            pady=10,
        ).pack(fill=tk.X)

        make_button(
            inner,
            "Simpan Pengaturan",
            self.save_roleplay_settings,
            variant="primary",
        ).pack(fill=tk.X, pady=(14, 4))
        tk.Label(
            inner,
            textvariable=self.roleplay_status_var,
            bg=PALETTE["surface"],
            fg=PALETTE["success"],
            font=(FONT_FAMILY, 8),
            anchor="w",
            justify="left",
            wraplength=340,
        ).pack(fill=tk.X)

        tk.Label(
            page,
            text="Pengaturan lain seperti gaya bahasa dan intensitas grup akan ditambahkan di sini.",
            bg=PALETTE["bg"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 8),
            anchor="w",
            justify="left",
            wraplength=370,
        ).pack(fill=tk.X, padx=26, pady=(6, 0))

        return page

    def show_dashboard(self) -> None:
        self.dashboard_page.tkraise()

    def show_roleplay_page(self) -> None:
        self.dialogue_length_var.set(get_dialogue_length())
        self._refresh_length_chips()
        self.roleplay_status_var.set("")
        self.roleplay_page.tkraise()

    def _select_dialogue_length(self, value: str) -> None:
        self.dialogue_length_var.set(value)
        self.roleplay_status_var.set("")
        self._refresh_length_chips()

    def _refresh_length_chips(self) -> None:
        selected = self.dialogue_length_var.get()
        if selected not in DIALOGUE_LENGTH_LABELS:
            selected = "medium"
            self.dialogue_length_var.set(selected)
        for value, button in self.length_buttons.items():
            active = value == selected
            button.configure(
                bg=PALETTE["accent"] if active else PALETTE["surface_alt"],
                fg=PALETTE["white"] if active else PALETTE["text"],
                activebackground=(
                    PALETTE["accent_hover"] if active else PALETTE["border"]
                ),
                activeforeground=PALETTE["white"] if active else PALETTE["text"],
                highlightbackground=(
                    PALETTE["accent"] if active else PALETTE["border"]
                ),
                highlightcolor=PALETTE["accent"] if active else PALETTE["border"],
            )
        self.dialogue_preview_var.set(DIALOGUE_PREVIEWS.get(selected, ""))

    def _clear_roleplay_status(self) -> None:
        self._roleplay_status_job = None
        if not self._closing:
            self.roleplay_status_var.set("")

    def save_roleplay_settings(self) -> None:
        try:
            value = set_dialogue_length(self.dialogue_length_var.get())
        except Exception as exc:
            self.roleplay_status_var.set(f"Gagal menyimpan pengaturan: {exc}")
            return
        self.dialogue_length_var.set(value)
        self._refresh_length_chips()
        label = DIALOGUE_LENGTH_LABELS.get(value, value).lower()
        self.roleplay_status_var.set(
            f"✓ Tersimpan. Dialog {label} dipakai pada balasan RP berikutnya."
        )
        if self._roleplay_status_job is not None:
            try:
                self.root.after_cancel(self._roleplay_status_job)
            except Exception:
                pass
        self._roleplay_status_job = self.root.after(4000, self._clear_roleplay_status)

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
        self.status_vars[idx].set(f"● {key} : {STATE_LABELS.get(state, state)}")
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
            win,
            bg=PALETTE["log_bg"],
            fg=PALETTE["log_fg"],
            insertbackground=PALETTE["log_fg"],
            font=("Consolas", 9),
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
        self.health_var.set("Health : mengecek...")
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
                msg = f"Health : OK (browser={started}, verified={verified})"
                color = STATE_COLORS["connected"]
        except urllib.error.HTTPError as exc:
            msg = f"Health : HTTP {exc.code}"
            color = STATE_COLORS["disconnect"]
        except Exception as exc:
            msg = f"Health : FAIL ({type(exc).__name__})"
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
        for job in (self._flush_job, self._status_job, self._roleplay_status_job):
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except Exception:
                    pass

        for idx in range(len(self.procs)):
            self.states[idx] = "disconnect"
            key = CMD_CONFIGS[idx]["status_key"]
            self.status_vars[idx].set(f"● {key} : {STATE_LABELS['disconnect']}")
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
