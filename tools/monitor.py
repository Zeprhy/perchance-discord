from __future__ import annotations

import ctypes
import logging
import os
import shutil
import sys
import threading
import time
import tkinter as tk
import traceback
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Optional

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core.config import (  # noqa: E402
    BRIDGE_STARTUP_WAIT_SECONDS as CONFIG_BRIDGE_WAIT_SECONDS,
    HISTORY_DIR,
    LOGS_DIR,
    PERCHANCE_API_URL,
    PERCHANCE_BEARER_TOKEN,
)
from core.nudge_settings import (  # noqa: E402
    GROUP_PROACTIVE_ENABLED,
    NudgeSettings,
    NudgeSettingsStore,
    SCENE_EVENT_FREQUENCY_CHANCE,
    TALKATIVENESS_PROBABILITY,
)
from core.runtime_settings import (  # noqa: E402
    DIALOGUE_LENGTH_LABELS,
    RUNTIME_MODE_LABELS,
    get_dialogue_length,
    normalize_runtime_mode,
    set_dialogue_length,
)
from tools.monitor_theme import (  # noqa: E402
    FONT_FAMILY,
    PALETTE,
    apply_theme,
    make_button,
    make_card,
    make_segmented_control,
    make_scrollable,
)
from tools.runtime_base import check_health  # noqa: E402
from tools.runtime_manager import RuntimeManager  # noqa: E402
from tools.runtime_models import (  # noqa: E402
    STATE_BRIDGE_UNAVAILABLE,
    STATE_CRASHED,
    STATE_DEGRADED,
    STATE_ERROR,
    STATE_HEALTHY,
    STATE_RECOVERY,
    STATE_STARTING,
    STATE_STOPPED,
    STATE_UNKNOWN,
    RUNTIME_DOCKER,
    RUNTIME_NATIVE,
    DetectionReport,
    PreflightResult,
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
    STATE_STOPPED: PALETTE["muted"],
    STATE_HEALTHY: PALETTE["success"],
    STATE_STARTING: PALETTE["warning"],
    STATE_DEGRADED: PALETTE["warning"],
    STATE_ERROR: PALETTE["danger"],
    STATE_UNKNOWN: PALETTE["muted"],
    # State hasil Batch B (Phase 5): crash vs recovery vs bridge putus.
    STATE_CRASHED: PALETTE["danger"],
    STATE_RECOVERY: PALETTE["warning"],
    STATE_BRIDGE_UNAVAILABLE: PALETTE["danger"],
}

STATE_LABELS = {
    "disconnect": "terputus",
    "processed": "menyala",
    "connected": "terhubung",
    STATE_STOPPED: "berhenti",
    STATE_HEALTHY: "terhubung",
    STATE_STARTING: "menyala",
    STATE_DEGRADED: "sebagian",
    STATE_ERROR: "bermasalah",
    STATE_UNKNOWN: "tidak diketahui",
    STATE_CRASHED: "crash",
    STATE_RECOVERY: "pulih otomatis",
    STATE_BRIDGE_UNAVAILABLE: "bridge putus",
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
        self.root.geometry("700x900")
        self.root.minsize(620, 760)
        self.root.resizable(True, True)
        self.root.attributes("-topmost", True)
        apply_theme(root)

        # Responsif: konten perluas saat jendela di-resize.
        self.root.grid_rowconfigure(0, weight=1)
        self.root.grid_columnconfigure(0, weight=1)

        self.logger = setup_monitor_logger()
        self.manager = RuntimeManager(
            base_dir=BASE_DIR,
            bridge_dir=BRIDGE_DIR,
            health_url=HEALTH_URL,
            health_token=PERCHANCE_BEARER_TOKEN,
            python_exe=PY_EXE,
            bridge_startup_wait=BRIDGE_STARTUP_WAIT_SECONDS,
            docker_startup_wait=max(120.0, BRIDGE_STARTUP_WAIT_SECONDS),
        )
        self.log_buffers: list[list[str]] = [[], []]
        self.log_windows: dict[int, tk.Toplevel] = {}
        self.log_texts: dict[int, tk.Text] = {}
        self._docker_log_jobs: dict[int, str] = {}
        self._docker_log_busy: dict[int, bool] = {}
        self.status_vars: list[tk.StringVar] = []
        self.status_labels: list[tk.Label] = []
        self._operation_running = False
        self._last_detection: Optional[DetectionReport] = None
        self._bridge_was_healthy = False

        self._closing = False
        self._flush_job: Optional[str] = None
        self._status_job: Optional[str] = None
        self._roleplay_status_job: Optional[str] = None
        # Guard agar worker background tidak menumpuk bila operasi lambat.
        self._status_worker_running = False
        self._health_check_running = False
        self._shutdown_thread: Optional[threading.Thread] = None

        self.dialogue_length_var = tk.StringVar(value=get_dialogue_length())
        self.dialogue_preview_var = tk.StringVar(value="")
        self.roleplay_status_var = tk.StringVar(value="")
        self.length_buttons: dict[str, tk.Button] = {}
        self.runtime_var = tk.StringVar(value=self.manager.selected_mode())
        self.runtime_active_var = tk.StringVar(value="Runtime aktif: mendeteksi...")
        self.preflight_var = tk.StringVar(value="Validasi belum dijalankan.")
        self.runtime_active_label: Optional[tk.Label] = None
        self.preflight_label: Optional[tk.Label] = None

        # Nudge: shared store yang sama dengan RPGroupCoordinator (via JSON),
        # sehingga pengaturan GUI bertahan dan diterapkan oleh bot tanpa restart.
        self.nudge_store = NudgeSettingsStore(HISTORY_DIR / "nudge_settings.json")
        self.nudge_channel_var = tk.StringVar(value="")
        self.nudge_status_var = tk.StringVar(value="")
        self.nudge_save_var = tk.StringVar(value="")
        self.nudge_save_label: Optional[tk.Label] = None
        self._nudge_save_job: Optional[str] = None
        self.nudge_widgets: dict[str, Any] = {}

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
        header.pack(fill=tk.X, padx=26, pady=(22, 8))
        tk.Label(
            header,
            text="Bot Monitor",
            bg=PALETTE["bg"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 20, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Perchance RP Dashboard",
            bg=PALETTE["bg"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 10),
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        status_card = make_card(page)
        status_card.pack(fill=tk.X, padx=26, pady=(0, 14))
        status_inner = tk.Frame(status_card, bg=PALETTE["surface"])
        status_inner.pack(fill=tk.X, padx=18, pady=14)
        tk.Label(
            status_inner,
            text="Status",
            bg=PALETTE["surface"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 11, "bold"),
            anchor="w",
        ).pack(anchor="w", pady=(0, 10))

        for cfg in CMD_CONFIGS:
            key = cfg["status_key"]
            var = tk.StringVar(value=f"● {key} : {STATE_LABELS[STATE_UNKNOWN]}")
            lbl = tk.Label(
                status_inner,
                textvariable=var,
                bg=PALETTE["surface"],
                fg=STATE_COLORS[STATE_UNKNOWN],
                font=(FONT_FAMILY, 10, "bold"),
                anchor="w",
            )
            lbl.pack(anchor="w", fill=tk.X, pady=3)
            self.status_vars.append(var)
            self.status_labels.append(lbl)

        self.health_var = tk.StringVar(value="Health : belum dicek")
        self.health_label = tk.Label(
            status_inner,
            textvariable=self.health_var,
            bg=PALETTE["surface"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 9),
            anchor="w",
        )
        self.health_label.pack(anchor="w", fill=tk.X, pady=(8, 0))

        self._build_runtime_card(page)

        role_card = tk.Frame(
            page,
            bg=PALETTE["accent"],
            highlightbackground=PALETTE["accent_hover"],
            highlightthickness=1,
            bd=0,
        )
        role_card.pack(fill=tk.X, padx=26, pady=(0, 18))
        make_button(
            role_card,
            "🎭  Pengaturan Roleplay   ›",
            self.show_roleplay_page,
            variant="ghost",
        ).pack(fill=tk.X, padx=2, pady=2)
        tk.Label(
            role_card,
            text="Atur panjang dialog, gaya bahasa, dan reaksi grup",
            bg=PALETTE["accent"],
            fg="#e8dcf7",
            font=(FONT_FAMILY, 9),
            anchor="w",
        ).pack(fill=tk.X, padx=20, pady=(0, 14))

        tk.Label(
            page,
            text="Kontrol Proses",
            bg=PALETTE["bg"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 11, "bold"),
            anchor="w",
        ).pack(fill=tk.X, padx=28, pady=(0, 8))

        controls = tk.Frame(page, bg=PALETTE["bg"])
        controls.pack(fill=tk.X, padx=26)
        controls.grid_columnconfigure(0, weight=1)
        controls.grid_columnconfigure(1, weight=1)

        make_button(
            controls,
            "Cek Log API",
            lambda: self.open_cmd_view(0, CMD_CONFIGS[0]["label"]),
        ).grid(row=0, column=0, sticky="ew", padx=(0, 5), pady=5)
        make_button(
            controls,
            "Cek Log Bot",
            lambda: self.open_cmd_view(1, CMD_CONFIGS[1]["label"]),
        ).grid(row=0, column=1, sticky="ew", padx=(5, 0), pady=5)
        make_button(
            controls,
            "Cek Health Server",
            self.check_server_health,
        ).grid(row=1, column=0, columnspan=2, sticky="ew", pady=5)
        make_button(
            controls,
            "Restart API",
            lambda: self.restart_manual(0),
        ).grid(row=2, column=0, sticky="ew", padx=(0, 5), pady=5)
        make_button(
            controls,
            "Restart Bot",
            lambda: self.restart_manual(1),
        ).grid(row=2, column=1, sticky="ew", padx=(5, 0), pady=5)
        make_button(
            controls,
            "■  Terminate Semua",
            self.terminate_all,
            variant="danger",
        ).grid(row=3, column=0, columnspan=2, sticky="ew", pady=(12, 6))

        return page

    def _build_runtime_card(self, page: tk.Frame) -> None:
        card = make_card(page)
        card.pack(fill=tk.X, padx=22, pady=(0, 10))
        inner = tk.Frame(card, bg=PALETTE["surface"])
        inner.pack(fill=tk.X, padx=16, pady=(9, 8))

        top = tk.Frame(inner, bg=PALETTE["surface"])
        top.pack(fill=tk.X)
        tk.Label(
            top,
            text="Runtime",
            bg=PALETTE["surface"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(side=tk.LEFT)
        for value in (RUNTIME_NATIVE, RUNTIME_DOCKER):
            tk.Radiobutton(
                top,
                text=RUNTIME_MODE_LABELS.get(value, value),
                variable=self.runtime_var,
                value=value,
                command=self._on_runtime_selected,
                bg=PALETTE["surface"],
                fg=PALETTE["text"],
                activebackground=PALETTE["surface"],
                activeforeground=PALETTE["text"],
                selectcolor=PALETTE["surface"],
                highlightthickness=0,
                bd=0,
                font=(FONT_FAMILY, 9, "bold"),
            ).pack(side=tk.LEFT, padx=(12, 0))

        self.runtime_active_label = tk.Label(
            inner,
            textvariable=self.runtime_active_var,
            bg=PALETTE["surface"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 8),
            anchor="w",
            justify="left",
            wraplength=380,
        )
        self.runtime_active_label.pack(fill=tk.X, pady=(4, 4))

        buttons = tk.Frame(inner, bg=PALETTE["surface"])
        buttons.pack(fill=tk.X)
        buttons.grid_columnconfigure(0, weight=1)
        buttons.grid_columnconfigure(1, weight=1)
        make_button(
            buttons,
            "Validate",
            self.validate_runtime,
            variant="secondary",
            pady=6,
        ).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        make_button(
            buttons,
            "Apply & Restart",
            self.apply_runtime,
            variant="primary",
            pady=6,
        ).grid(row=0, column=1, sticky="ew", padx=(4, 0))

        self.preflight_label = tk.Label(
            inner,
            textvariable=self.preflight_var,
            bg=PALETTE["surface"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 8),
            anchor="w",
            justify="left",
            wraplength=380,
        )
        self.preflight_label.pack(fill=tk.X, pady=(5, 0))

    def _build_roleplay_page(self) -> tk.Frame:
        page = tk.Frame(self.page_host, bg=PALETTE["bg"])
        page.grid_columnconfigure(0, weight=1)

        # ---- Header selalu terlihat: tombol Kembali ----
        header = tk.Frame(page, bg=PALETTE["bg"])
        header.pack(fill=tk.X, padx=26, pady=(16, 0))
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

        # ---- Judul + deskripsi + submenu tetap di atas (tidak di-scroll) ----
        top = tk.Frame(page, bg=PALETTE["bg"])
        top.pack(fill=tk.X)

        title_label = tk.Label(
            top,
            text="Pengaturan Roleplay",
            bg=PALETTE["bg"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 20, "bold"),
            anchor="w",
        )
        title_label.pack(fill=tk.X, padx=28, pady=(12, 2))

        desc_label = tk.Label(
            top,
            text="Atur panjang dan gaya dialog karakter.",
            bg=PALETTE["bg"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 10),
            anchor="w",
            justify="left",
        )
        desc_label.pack(fill=tk.X, padx=28, pady=(0, 10))

        # ---- Submenu navigasi: Panjang Dialog / Nudge ----
        submenu_bar = tk.Frame(top, bg=PALETTE["bg"])
        submenu_bar.pack(fill=tk.X, padx=28, pady=(0, 12))
        self.roleplay_submenu_var = tk.StringVar(value="dialog")
        submenu_cards = make_segmented_control(
            submenu_bar,
            [
                {"value": "dialog", "label": "📄  Panjang Dialog"},
                {"value": "nudge", "label": "🔔  Nudge"},
            ],
            selected="dialog",
            on_select=self._on_roleplay_submenu_changed,
        )
        submenu_cards.pack(fill=tk.X)

        # ---- Indikator perubahan belum disimpan ----
        self.roleplay_dirty_var = tk.BooleanVar(value=False)
        self._dialog_dirty = False
        self._nudge_dirty = False
        self.roleplay_dirty_label = tk.Label(
            top,
            text="",
            bg=PALETTE["bg"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 8, "bold"),
            anchor="w",
        )
        self.roleplay_dirty_label.pack(fill=tk.X, padx=28, pady=(0, 8))

        # ---- Konten scrollable; hanya panel submenu aktif yang di-pack ----
        body = tk.Frame(page, bg=PALETTE["bg"])
        body.pack(fill=tk.BOTH, expand=True)
        _canvas, _scrollbar, scroll_inner = make_scrollable(body)

        self.roleplay_dialog_panel = tk.Frame(scroll_inner, bg=PALETTE["bg"])
        self.roleplay_nudge_panel = tk.Frame(scroll_inner, bg=PALETTE["bg"])
        self.roleplay_dialog_panel.pack(fill=tk.X)
        self.roleplay_nudge_panel.pack_forget()

        # ---- Card: Panjang Dialog ----
        card = make_card(self.roleplay_dialog_panel)
        card.pack(fill=tk.X, padx=28, pady=(0, 14))
        inner = tk.Frame(card, bg=PALETTE["surface"])
        inner.pack(fill=tk.X, padx=20, pady=18)
        inner.grid_columnconfigure(0, weight=1)

        row = 0
        tk.Label(
            inner,
            text="Panjang Dialog",
            bg=PALETTE["surface"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 11, "bold"),
            anchor="w",
        ).grid(row=row, column=0, sticky="ew")
        row += 1

        section_desc = tk.Label(
            inner,
            text="Pilih seberapa detail balasan RP. Perubahan langsung dipakai pada balasan berikutnya.",
            bg=PALETTE["surface"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 9),
            anchor="w",
            justify="left",
        )
        section_desc.grid(row=row, column=0, sticky="ew", pady=(4, 12))
        row += 1

        options = [
            {"value": "short", "label": DIALOGUE_LENGTH_LABELS["short"]},
            {"value": "medium", "label": DIALOGUE_LENGTH_LABELS["medium"]},
            {"value": "long", "label": DIALOGUE_LENGTH_LABELS["long"]},
        ]
        seg = make_segmented_control(
            inner,
            options,
            selected=self.dialogue_length_var.get(),
            on_select=self._select_dialogue_length,
        )
        seg.grid(row=row, column=0, sticky="ew", pady=(0, 14))
        # Simpan referensi kartu agar _refresh_length_chips dapat menyegarkan sorotan.
        self.length_buttons = {
            opt["value"]: card_btn
            for opt, card_btn in zip(options, seg.segmented_cards)
        }
        row += 1

        tk.Label(
            inner,
            text="Contoh hasil",
            bg=PALETTE["surface"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 9, "bold"),
            anchor="w",
        ).grid(row=row, column=0, sticky="ew", pady=(16, 4))
        row += 1

        preview_label = tk.Label(
            inner,
            textvariable=self.dialogue_preview_var,
            bg=PALETTE["surface_alt"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 10),
            justify="left",
            anchor="w",
            padx=14,
            pady=12,
        )
        preview_label.grid(row=row, column=0, sticky="ew")
        row += 1

        make_button(
            inner,
            "Simpan Pengaturan",
            self.save_roleplay_settings,
            variant="primary",
        ).grid(row=row, column=0, sticky="ew", pady=(16, 4))
        row += 1

        status_label = tk.Label(
            inner,
            textvariable=self.roleplay_status_var,
            bg=PALETTE["surface"],
            fg=PALETTE["success"],
            font=(FONT_FAMILY, 9),
            anchor="w",
            justify="left",
        )
        status_label.grid(row=row, column=0, sticky="ew")

        # ---- Dynamic wraplength agar teks tidak terpotong saat jendela di-resize ----
        def _sync_wraplength(_event=None) -> None:
            width = page.winfo_width()
            wrap = max(250, width - 120)
            for lbl in (desc_label, section_desc, preview_label, status_label):
                try:
                    lbl.configure(wraplength=wrap)
                except tk.TclError:
                    pass

        page.bind("<Configure>", lambda _e: _sync_wraplength())
        _sync_wraplength()

        self._build_nudge_card(self.roleplay_nudge_panel)

        # Lacak perubahan form agar indikator "belum disimpan" akurat.
        self.dialogue_length_var.trace_add("write", self._mark_dialog_dirty)
        for var in (
            self.nudge_talkativeness_var,
            self.nudge_talkativeness_custom_var,
            self.nudge_freq_var,
            *self.nudge_bool_vars.values(),
            *self.nudge_adv_vars.values(),
        ):
            var.trace_add("write", self._mark_nudge_dirty)

        return page

    # ------------------------------------------------------------------ nudge

    def _build_nudge_card(self, page: tk.Frame) -> None:
        """Kartu pengaturan Nudge per-channel (kontrol interaksi otomatis)."""
        card = make_card(page)
        card.pack(fill=tk.X, padx=22, pady=(0, 12))
        inner = tk.Frame(card, bg=PALETTE["surface"])
        inner.pack(fill=tk.X, padx=16, pady=14)

        tk.Label(
            inner,
            text="Nudge — Interaksi Otomatis per-Channel",
            bg=PALETTE["surface"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            inner,
            text="Atur seberapa aktif karakter berinisiatif dan seberapa sering event adegan muncul.",
            bg=PALETTE["surface"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 8),
            anchor="w",
            justify="left",
        ).pack(anchor="w", fill=tk.X, pady=(2, 10))

        self.nudge_desc_label = tk.Label(
            inner,
            text="Atur seberapa aktif karakter berinisiatif dan seberapa sering event adegan muncul.",
            bg=PALETTE["surface"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 8),
            anchor="w",
            justify="left",
        )
        self.nudge_desc_label.pack(anchor="w", fill=tk.X, pady=(2, 10))

        def _sync_nudge_desc_wraplength(_event=None) -> None:
            width = inner.winfo_width()
            if width > 40:
                self.nudge_desc_label.configure(wraplength=max(250, width - 40))

        inner.bind("<Configure>", _sync_nudge_desc_wraplength, add="+")
        _sync_nudge_desc_wraplength()

        # ---- 1. Channel Configuration ----
        chan_section = tk.Frame(inner, bg=PALETTE["surface"])
        chan_section.pack(fill=tk.X, pady=(0, 10))

        tk.Label(
            chan_section,
            text="Konfigurasi Channel",
            bg=PALETTE["surface"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(anchor="w")

        chan_row = tk.Frame(chan_section, bg=PALETTE["surface"])
        chan_row.pack(fill=tk.X, pady=(6, 4))
        tk.Label(
            chan_row,
            text="Channel ID:",
            bg=PALETTE["surface"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(side=tk.LEFT)
        chan_entry = tk.Entry(
            chan_row,
            textvariable=self.nudge_channel_var,
            font=(FONT_FAMILY, 10),
            bg=PALETTE["surface_alt"],
            fg=PALETTE["text"],
            insertbackground=PALETTE["text"],
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=PALETTE["border"],
            highlightcolor=PALETTE["accent"],
        )
        chan_entry.pack(side=tk.LEFT, padx=(8, 8), ipady=3, fill=tk.X, expand=True)
        make_button(
            chan_row,
            "Muat",
            self._load_nudge_settings,
            variant="secondary",
        ).pack(side=tk.LEFT, ipady=2)
        self.nudge_widgets["chan_entry"] = chan_entry

        tk.Label(
            chan_section,
            text="Cara dapatkan ID: aktifkan Developer Mode di Discord, klik kanan channel → Salin ID.",
            bg=PALETTE["surface"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 8),
            anchor="w",
            justify="left",
        ).pack(anchor="w", pady=(4, 0))

        self.nudge_override_indicator = tk.Label(
            chan_section,
            text="",
            bg=PALETTE["surface"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 8, "bold"),
            anchor="w",
        )
        self.nudge_override_indicator.pack(anchor="w", pady=(6, 0))

        # Main toggle.
        self.nudge_toggle_btn = make_button(
            inner,
            "🔔 Nyalakan Nudge",
            self._toggle_nudge_enabled,
            variant="success",
        )
        self.nudge_toggle_btn.pack(anchor="w", pady=(0, 4))

        self.nudge_active_indicator = tk.Label(
            inner,
            text="",
            bg=PALETTE["surface"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 9, "bold"),
            anchor="w",
        )
        self.nudge_active_indicator.pack(anchor="w", pady=(0, 10))

        # ---- 3. Talkativeness (6 kartu pilih + input kustom kondisional) ----
        talk_section = tk.Frame(inner, bg=PALETTE["surface"])
        talk_section.pack(fill=tk.X, pady=(12, 6))

        tk.Label(
            talk_section,
            text="Talkativeness",
            bg=PALETTE["surface"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(anchor="w")

        talk_descs = {
            "silent": "Jarang berinisiatif.",
            "shy": "Kadang berbicara.",
            "balanced": "Campuran aktif dan diam.",
            "talkative": "Cenderung memulai topik.",
            "very_talkative": "Sering berinisiatif.",
            "custom": "Nilai 0–100 sesuai keinginan.",
        }
        talk_opts = [
            {"value": value, "label": label, "desc": talk_descs[value]}
            for value, label in (
                ("silent", "Diam"),
                ("shy", "Pemalu"),
                ("balanced", "Seimbang"),
                ("talkative", "Aktif"),
                ("very_talkative", "Sangat Aktif"),
                ("custom", "Kustom"),
            )
        ]
        self.nudge_talkativeness_var = tk.StringVar(value="balanced")
        self.nudge_talkativeness_descs = talk_descs
        self.nudge_talkativeness_segmented = make_segmented_control(
            talk_section,
            talk_opts,
            selected=self.nudge_talkativeness_var.get(),
            on_select=self._on_talkativeness_changed,
        )
        self.nudge_talkativeness_segmented.pack(fill=tk.X, pady=(6, 0))
        self.nudge_talkativeness_cards = {
            opt["value"]: card
            for opt, card in zip(talk_opts, self.nudge_talkativeness_segmented.segmented_cards)
        }

        self.nudge_talkativeness_desc_label = tk.Label(
            talk_section,
            text=talk_descs["balanced"],
            bg=PALETTE["surface"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 8),
            anchor="w",
            justify="left",
        )
        self.nudge_talkativeness_desc_label.pack(anchor="w", pady=(4, 0))

        # Input custom 0–100 (hanya muncul saat "Kustom" dipilih).
        self.nudge_talkativeness_custom_var = tk.StringVar(value="")
        self.nudge_talkativeness_custom_frame = tk.Frame(
            talk_section, bg=PALETTE["surface"]
        )
        self.nudge_talkativeness_custom_entry = tk.Entry(
            self.nudge_talkativeness_custom_frame,
            textvariable=self.nudge_talkativeness_custom_var,
            font=(FONT_FAMILY, 10),
            width=6,
            bg=PALETTE["surface_alt"],
            fg=PALETTE["text"],
            insertbackground=PALETTE["text"],
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=PALETTE["border"],
            highlightcolor=PALETTE["accent"],
        )
        self.nudge_talkativeness_custom_entry.pack(side=tk.LEFT, ipady=3)
        tk.Label(
            self.nudge_talkativeness_custom_frame,
            text="(0–100)",
            bg=PALETTE["surface"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 9),
            anchor="w",
        ).pack(side=tk.LEFT, padx=(6, 0))
        self.nudge_talkativeness_custom_frame.pack_forget()

        self._refresh_nudge_talkativeness_display()

        # ---- 4. Frekuensi Event Adegan (4 kartu pilih) ----
        freq_section = tk.Frame(inner, bg=PALETTE["surface"])
        freq_section.pack(fill=tk.X, pady=(12, 6))

        tk.Label(
            freq_section,
            text="Frekuensi Event Adegan",
            bg=PALETTE["surface"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(anchor="w")

        freq_descs = {
            "rare": "Event jarang terjadi.",
            "occasional": "Event sesekali terjadi.",
            "frequent": "Event sering terjadi.",
            "very_frequent": "Event sangat sering terjadi.",
        }
        freq_opts = [
            {"value": value, "label": label, "desc": freq_descs[value]}
            for value, label in (
                ("rare", "Jarang"),
                ("occasional", "Sesekali"),
                ("frequent", "Sering"),
                ("very_frequent", "Sangat Sering"),
            )
        ]
        self.nudge_freq_var = tk.StringVar(value="occasional")
        self.nudge_freq_descs = freq_descs
        self.nudge_freq_segmented = make_segmented_control(
            freq_section,
            freq_opts,
            selected=self.nudge_freq_var.get(),
            on_select=self._on_freq_changed,
        )
        self.nudge_freq_segmented.pack(fill=tk.X, pady=(6, 0))
        self.nudge_freq_cards = {
            opt["value"]: card
            for opt, card in zip(freq_opts, self.nudge_freq_segmented.segmented_cards)
        }
        self.nudge_freq_desc_label = tk.Label(
            freq_section,
            text=freq_descs["occasional"],
            bg=PALETTE["surface"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 8),
            anchor="w",
            justify="left",
        )
        self.nudge_freq_desc_label.pack(anchor="w", pady=(4, 0))
        self._refresh_nudge_freq_display()

        # ---- 5. Perilaku Interaksi (4 toggle, grid 2 kolom lebar → 1 kolom sempit) ----
        inter_section = tk.Frame(inner, bg=PALETTE["surface"])
        inter_section.pack(fill=tk.X, pady=(12, 6))

        tk.Label(
            inter_section,
            text="Perilaku Interaksi",
            bg=PALETTE["surface"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            inter_section,
            text="Aktifkan atau nonaktifkan jenis interaksi yang diizinkan bot.",
            bg=PALETTE["surface"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 8),
            anchor="w",
            justify="left",
        ).pack(anchor="w", pady=(2, 8))

        self.nudge_bool_vars: dict[str, tk.BooleanVar] = {}
        self.nudge_bool_chks: dict[str, tk.Checkbutton] = {}
        self.nudge_bool_cells: dict[str, tk.Frame] = {}
        bool_keys = (
            "allow_character_to_character",
            "allow_character_to_user",
            "allow_solo_activity",
            "allow_random_scene_events",
        )
        bool_labels = {
            "allow_character_to_character": "Karakter–Karakter",
            "allow_character_to_user": "Karakter–User",
            "allow_solo_activity": "Solo Activity",
            "allow_random_scene_events": "Event Acak",
        }
        bool_descs = {
            "allow_character_to_character": "Balasan antar karakter.",
            "allow_character_to_user": "Balasan langsung ke user.",
            "allow_solo_activity": "Aktivitas tanpa user lain.",
            "allow_random_scene_events": "Event adegan secara acak.",
        }
        self.nudge_bool_breakpoint = 620

        self.nudge_bool_grid = tk.Frame(inter_section, bg=PALETTE["surface"])
        self.nudge_bool_grid.pack(fill=tk.X)

        for i, key in enumerate(bool_keys):
            var = tk.BooleanVar(value=True)
            self.nudge_bool_vars[key] = var
            cell = tk.Frame(self.nudge_bool_grid, bg=PALETTE["surface"])
            self.nudge_bool_cells[key] = cell
            chk = tk.Checkbutton(
                cell,
                text=bool_labels[key],
                variable=var,
                bg=PALETTE["surface"],
                fg=PALETTE["text"],
                selectcolor=PALETTE["accent_soft"],
                activebackground=PALETTE["surface"],
                activeforeground=PALETTE["text"],
                font=(FONT_FAMILY, 9, "bold"),
                highlightthickness=0,
                bd=0,
                cursor="hand2",
                anchor="w",
            )
            chk.pack(anchor="w")
            self.nudge_bool_chks[key] = chk
            tk.Label(
                cell,
                text=bool_descs[key],
                bg=PALETTE["surface"],
                fg=PALETTE["muted"],
                font=(FONT_FAMILY, 7),
                anchor="w",
                justify="left",
            ).pack(anchor="w", pady=(1, 0))

        def _relayout_bool_toggles(_event=None) -> None:
            width = self.nudge_bool_grid.winfo_width()
            cols = 2 if width > self.nudge_bool_breakpoint else 1
            for i, key in enumerate(bool_keys):
                row = i if cols == 1 else i // 2
                col = 0 if cols == 1 else i % 2
                self.nudge_bool_cells[key].grid(
                    row=row, column=col, sticky="ew", padx=(0, 8), pady=2
                )
            if cols == 1:
                self.nudge_bool_grid.grid_columnconfigure(0, weight=1)
                self.nudge_bool_grid.grid_columnconfigure(1, weight=0)
            else:
                self.nudge_bool_grid.grid_columnconfigure(0, weight=1)
                self.nudge_bool_grid.grid_columnconfigure(1, weight=1)

        inner.bind("<Configure>", lambda _e: _relayout_bool_toggles())
        _relayout_bool_toggles()

        # ---- 6. Advanced Settings (collapsible / expandable) ----
        adv_section = tk.Frame(inner, bg=PALETTE["surface"])
        adv_section.pack(fill=tk.X, pady=(12, 6))

        adv_header = tk.Frame(adv_section, bg=PALETTE["surface"])
        adv_header.pack(fill=tk.X)
        tk.Label(
            adv_header,
            text="Pengaturan Lanjutan",
            bg=PALETTE["surface"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(side=tk.LEFT)
        self.nudge_adv_expanded = tk.BooleanVar(value=False)
        self.nudge_adv_toggle_btn = make_button(
            adv_header,
            "▶  Tampilkan Lanjutan",
            self._toggle_nudge_advanced,
            variant="ghost",
        )
        self.nudge_adv_toggle_btn.pack(side=tk.RIGHT)

        self.nudge_adv_content = tk.Frame(adv_section, bg=PALETTE["surface"])
        self.nudge_adv_content.pack_forget()

        self.nudge_adv_vars: dict[str, tk.StringVar] = {}
        adv_entries = [
            ("Idle Duration (detik)", "idle_seconds", "180"),
            ("Cooldown (detik)", "cooldown", "300"),
            ("Maks Interaksi per Jam", "max_per_hour", "3"),
            ("Jeda Minimum Event (detik)", "min_scene_event_interval", "60"),
        ]
        for label, key, default in adv_entries:
            var = tk.StringVar(value=default)
            self.nudge_adv_vars[key] = var
            row = tk.Frame(self.nudge_adv_content, bg=PALETTE["surface"])
            row.pack(fill=tk.X, pady=(4, 0))
            tk.Label(
                row,
                text=label,
                bg=PALETTE["surface"],
                fg=PALETTE["text"],
                font=(FONT_FAMILY, 9, "bold"),
                anchor="w",
            ).pack(anchor="w")
            ent = tk.Entry(
                row,
                textvariable=var,
                font=(FONT_FAMILY, 9),
                width=6,
                bg=PALETTE["surface_alt"],
                fg=PALETTE["text"],
                insertbackground=PALETTE["text"],
                relief="flat",
                bd=0,
                highlightthickness=1,
                highlightbackground=PALETTE["border"],
                highlightcolor=PALETTE["accent"],
            )
            ent.pack(anchor="w", pady=(2, 0), ipady=2)

        # ---- 7. Action Area ----
        action_section = tk.Frame(inner, bg=PALETTE["surface"])
        action_section.pack(fill=tk.X, pady=(12, 6))

        tk.Label(
            action_section,
            text="Aksi",
            bg=PALETTE["surface"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(anchor="w")

        action_row = tk.Frame(action_section, bg=PALETTE["surface"])
        action_row.pack(fill=tk.X, pady=(6, 0))
        make_button(
            action_row,
            "💾 Simpan",
            self._save_nudge_settings,
            variant="primary",
        ).pack(side=tk.LEFT, padx=(0, 4))
        make_button(
            action_row,
            "🔄 Reset ke Default",
            self._reset_nudge_settings,
            variant="secondary",
        ).pack(side=tk.LEFT)

        self.nudge_status_label = tk.Label(
            action_section,
            textvariable=self.nudge_status_var,
            bg=PALETTE["surface"],
            fg=PALETTE["success"],
            font=(FONT_FAMILY, 9),
            anchor="w",
            justify="left",
        )
        self.nudge_status_label.pack(fill=tk.X, pady=(8, 0))

        # Status hasil penyimpanan Nudge (terpisah dari indikator status live).
        self.nudge_save_label = tk.Label(
            action_section,
            textvariable=self.nudge_save_var,
            bg=PALETTE["surface"],
            fg=PALETTE["success"],
            font=(FONT_FAMILY, 9),
            anchor="w",
            justify="left",
        )
        self.nudge_save_label.pack(fill=tk.X, pady=(4, 0))

        # Dynamic wraplength untuk status nudge agar tidak terpotong saat resize.
        def _sync_nudge_status_wraplength(_event=None) -> None:
            width = inner.winfo_width()
            if width > 40:
                self.nudge_status_label.configure(wraplength=max(250, width - 100))

        inner.bind("<Configure>", _sync_nudge_status_wraplength, add="+")
        _sync_nudge_status_wraplength()

    def _set_nudge_status(self, msg: str, color_name: str = "success") -> None:
        self.nudge_status_var.set(msg)
        color = {
            "success": PALETTE["success"],
            "warning": PALETTE["warning"],
            "danger": PALETTE["danger"],
            "muted": PALETTE["muted"],
        }.get(color_name, PALETTE["muted"])
        if self.nudge_status_label is not None:
            self.nudge_status_label.config(fg=color)

    def _set_nudge_save_status(
        self, msg: str, color_name: str = "success", clear_ms: int = 8000
    ) -> None:
        """Tampilkan status hasil SIMPAN Nudge (terpisah dari indikator live).

        Pesan menyebutkan secara terpisah status penyimpanan (terverifikasi di
        disk) dan status runtime (belum/masih akan diterapkan). Tidak pernah
        mengklaim "sudah diterapkan" bila penerapan runtime belum terjadi.
        """
        if self._nudge_save_job is not None:
            try:
                self.root.after_cancel(self._nudge_save_job)
            except Exception:
                pass
            self._nudge_save_job = None
        self.nudge_save_var.set(msg)
        color = {
            "success": PALETTE["success"],
            "warning": PALETTE["warning"],
            "danger": PALETTE["danger"],
            "muted": PALETTE["muted"],
        }.get(color_name, PALETTE["muted"])
        if self.nudge_save_label is not None:
            self.nudge_save_label.config(fg=color)
        if clear_ms > 0 and not self._closing:
            self._nudge_save_job = self.root.after(
                clear_ms, self._clear_nudge_save_status
            )

    def _clear_nudge_save_status(self) -> None:
        self._nudge_save_job = None
        if not self._closing:
            self.nudge_save_var.set("")

    def _current_channel_id(self) -> Optional[int]:
        text = (self.nudge_channel_var.get() or "").strip()
        if not text:
            return None
        try:
            return int(text)
        except ValueError:
            return None

    def _load_nudge_settings(self) -> None:
        channel_id = self._current_channel_id()
        if channel_id is None:
            self._set_nudge_status(
                "Masukkan Channel ID yang valid (angka).", "warning"
            )
            return
        # Baca ulang dari disk: nilai yang tampil harus berasal dari konfigurasi
        # tersimpan (bukan state GUI yang mungkin sudah usang).
        self.nudge_store.reload()
        settings = self.nudge_store.get(channel_id)
        self.nudge_talkativeness_var.set(settings.talkativeness)
        if (
            settings.talkativeness == "custom"
            and settings.talkativeness_value is not None
        ):
            self.nudge_talkativeness_custom_var.set(
                str(settings.talkativeness_value)
            )
        else:
            self.nudge_talkativeness_custom_var.set("")
        self._refresh_nudge_talkativeness_display()
        self.nudge_freq_var.set(settings.scene_event_frequency)
        for key, bvar in self.nudge_bool_vars.items():
            bvar.set(getattr(settings, key))
        self.nudge_adv_vars["idle_seconds"].set(str(settings.idle_seconds))
        self.nudge_adv_vars["cooldown"].set(str(settings.cooldown))
        self.nudge_adv_vars["max_per_hour"].set(str(settings.max_per_hour))
        self.nudge_adv_vars[
            "min_scene_event_interval"
        ].set(str(settings.min_scene_event_interval))
        self._set_nudge_status(f"Pengaturan channel {channel_id} dimuat.", "muted")
        self._refresh_nudge_status_indicator(channel_id)
        self._refresh_nudge_override_indicator(channel_id)
        self._nudge_dirty = False
        self._refresh_roleplay_dirty_label()

    def _refresh_nudge_override_indicator(self, channel_id: int) -> None:
        """Perbarui indikator apakah channel punya override atau mewarisi .env."""
        key = str(channel_id)
        if key in self.nudge_store._overrides:
            self.nudge_override_indicator.configure(text="Override aktif (custom)")
        else:
            self.nudge_override_indicator.configure(
                text="Menginherit konfigurasi .env"
            )

    def _refresh_nudge_status_indicator(self, channel_id: int) -> None:
        """Sinkronkan indikator status Nudge dengan konfigurasi sebenarnya.

        Menampilkan:
        - DIBLOKIR GLOBAL (peringatan) bila GROUP_PROACTIVE_ENABLED OFF.
        - ● AKTIF (hijau) bila channel enabled + global ON.
        - ● NONAKTIF (merah/abu-abu) bila channel disabled + global ON.

        Sinkronkan teks tombol, variant tombol, dan teks status singkat.
        """
        settings = self.nudge_store.get(channel_id)

        if not GROUP_PROACTIVE_ENABLED:
            self.nudge_active_indicator.configure(
                text="● DIBLOKIR GLOBAL", fg=PALETTE["warning"]
            )
            self.nudge_status_var.set(
                "Nudge diblokir oleh pengaturan global .env."
            )
            # Tombol tetap menunjukkan preferensi per-channel, namun efektifnya off.
            if settings.enabled:
                self.nudge_toggle_btn.configure(text="🔕 Matikan Nudge")
                self._apply_button_variant(self.nudge_toggle_btn, "danger")
            else:
                self.nudge_toggle_btn.configure(text="🔔 Nyalakan Nudge")
                self._apply_button_variant(self.nudge_toggle_btn, "success")
            return

        if settings.enabled:
            self.nudge_active_indicator.configure(
                text="● AKTIF", fg=PALETTE["success"]
            )
            self.nudge_status_var.set("Interaksi otomatis diizinkan.")
            self.nudge_toggle_btn.configure(text="🔕 Matikan Nudge")
            self._apply_button_variant(self.nudge_toggle_btn, "danger")
        else:
            self.nudge_active_indicator.configure(
                text="● NONAKTIF", fg=PALETTE["danger"]
            )
            self.nudge_status_var.set(
                "Karakter tidak akan memulai interaksi otomatis."
            )
            self.nudge_toggle_btn.configure(text="🔔 Nyalakan Nudge")
            self._apply_button_variant(self.nudge_toggle_btn, "success")

    def _apply_button_variant(
        self, button: tk.Button, variant: str
    ) -> None:
        """Terapkan warna tombol sesuai variant (secondary/primary/danger/success)."""
        styles = {
            "primary": (
                PALETTE["accent"],
                PALETTE["white"],
                PALETTE["accent_hover"],
                PALETTE["accent"],
            ),
            "secondary": (
                PALETTE["surface_alt"],
                PALETTE["text"],
                PALETTE["accent_hover"],
                PALETTE["border"],
            ),
            "danger": (
                PALETTE["danger"],
                PALETTE["white"],
                PALETTE["danger_hover"],
                PALETTE["danger"],
            ),
            "success": (
                PALETTE["success"],
                PALETTE["white"],
                PALETTE["accent_hover"],
                PALETTE["success"],
            ),
        }
        bg, fg, active, highlight = styles.get(
            variant, styles["secondary"]
        )
        button.configure(
            bg=bg,
            fg=fg,
            activebackground=active,
            activeforeground=fg,
            highlightbackground=highlight,
            highlightcolor=highlight,
        )

    def _toggle_nudge_enabled(self) -> None:
        channel_id = self._current_channel_id()
        if channel_id is None:
            self._set_nudge_status(
                "Masukkan Channel ID yang valid (angka).", "warning"
            )
            return
        settings = self.nudge_store.get(channel_id)
        settings.enabled = not settings.enabled
        if not self.nudge_store.set(channel_id, settings):
            # Simpan gagal: jangan klaim berhasil; kembalikan tampilan ke disk.
            self.nudge_store.reload()
            self._load_nudge_settings()
            msg = (
                f"✗ Gagal menyimpan Nudge channel {channel_id}. "
                "Perubahan TIDAK tersimpan dan tidak diterapkan."
            )
            self._set_nudge_status(msg, "danger")
            self._set_nudge_save_status(msg, "danger")
            return
        # Verifikasi: baca ulang dari disk; jangan klaim berhasil hanya karena
        # fungsi save dipanggil.
        self.nudge_store.reload()
        if self.nudge_store.get(channel_id).enabled != settings.enabled:
            msg = (
                f"✗ Verifikasi gagal: Nudge channel {channel_id} di disk tidak "
                "berubah sesuai permintaan."
            )
            self._set_nudge_status(msg, "danger")
            self._set_nudge_save_status(msg, "danger")
            return
        self._refresh_nudge_status_indicator(channel_id)
        self._set_nudge_save_status(
            f"✓ Nudge {'diaktifkan' if settings.enabled else 'dinonaktifkan'} untuk "
            f"channel {channel_id} (terverifikasi di disk). Runtime: akan diterapkan "
            f"otomatis tanpa restart pada siklus pengecekan berikutnya (belum segera).",
            "success",
        )

    def _save_nudge_settings(self) -> None:
        channel_id = self._current_channel_id()
        if channel_id is None:
            self._set_nudge_status(
                "Masukkan Channel ID yang valid (angka).", "warning"
            )
            return
        settings = self.nudge_store.get(channel_id)
        settings.talkativeness = self.nudge_talkativeness_var.get()
        if settings.talkativeness == "custom":
            raw = (self.nudge_talkativeness_custom_var.get() or "").strip()
            if raw:
                try:
                    val = int(raw)
                except ValueError:
                    self._set_nudge_status(
                        "Talkativeness custom harus angka 0-100.", "warning"
                    )
                    return
                if val < 0 or val > 100:
                    self._set_nudge_status(
                        "Talkativeness custom harus antara 0 dan 100.", "warning"
                    )
                    return
                settings.talkativeness_value = val
            else:
                settings.talkativeness_value = None
        else:
            settings.talkativeness_value = None
        settings.scene_event_frequency = self.nudge_freq_var.get()
        for key, bvar in self.nudge_bool_vars.items():
            setattr(settings, key, bvar.get())
        try:
            settings.idle_seconds = float(
                self.nudge_adv_vars["idle_seconds"].get() or "180"
            )
            settings.cooldown = float(self.nudge_adv_vars["cooldown"].get() or "300")
            settings.max_per_hour = int(
                self.nudge_adv_vars["max_per_hour"].get() or "3"
            )
            settings.min_scene_event_interval = float(
                self.nudge_adv_vars["min_scene_event_interval"].get() or "60"
            )
        except ValueError:
            self._set_nudge_status("Nilai advanced harus berupa angka.", "warning")
            return
        if settings.idle_seconds < 10:
            self._set_nudge_status("Idle duration minimal 10 detik.", "warning")
            return
        if settings.max_per_hour < 1 or settings.max_per_hour > 24:
            self._set_nudge_status(
                "Maks interaksi per jam harus 1-24.", "warning"
            )
            return
        if settings.min_scene_event_interval < 0:
            self._set_nudge_status("Jeda scene event tidak boleh negatif.", "warning")
            return
        saved = self.nudge_store.set(channel_id, settings)
        if not saved:
            # Simpan gagal: jangan klaim berhasil; muat ulang dari disk.
            self.nudge_store.reload()
            self._load_nudge_settings()
            msg = (
                f"✗ Gagal menyimpan pengaturan Nudge channel {channel_id}. "
                "Perubahan TIDAK tersimpan dan tidak diterapkan."
            )
            self._set_nudge_status(msg, "danger")
            self._set_nudge_save_status(msg, "danger")
            return
        # Verifikasi: baca ulang dari disk dan bandingkan dengan yang diminta.
        # Jangan klaim berhasil hanya karena fungsi save dipanggil.
        self.nudge_store.reload()
        persisted = self.nudge_store.get(channel_id)
        if persisted.as_dict() != settings.as_dict():
            msg = (
                f"✗ Verifikasi gagal channel {channel_id}: isi di disk berbeda "
                "dari yang diminta. Perubahan tidak dipastikan tersimpan."
            )
            self._set_nudge_status(msg, "danger")
            self._set_nudge_save_status(msg, "danger")
            return
        self._refresh_nudge_status_indicator(channel_id)
        self._set_nudge_status(
            f"✓ Pengaturan Nudge channel {channel_id} tersimpan & terverifikasi di disk.",
            "success",
        )
        self._set_nudge_save_status(
            f"Runtime: akan diterapkan otomatis tanpa restart pada siklus pengecekan "
            f"berikutnya (belum segera).",
            "success",
        )
        self._nudge_dirty = False
        self._refresh_roleplay_dirty_label()

    def _reset_nudge_settings(self) -> None:
        channel_id = self._current_channel_id()
        if channel_id is None:
            self._set_nudge_status(
                "Masukkan Channel ID yang valid (angka).", "warning"
            )
            return
        reset_ok = self.nudge_store.reset(channel_id)
        if not reset_ok:
            self.nudge_store.reload()
            self._load_nudge_settings()
            msg = (
                f"✗ Gagal mereset Nudge channel {channel_id} ke default .env. "
                "Perubahan TIDAK diterapkan."
            )
            self._set_nudge_status(msg, "danger")
            self._set_nudge_save_status(msg, "danger")
            return
        settings = self.nudge_store.get(channel_id)
        self.nudge_talkativeness_var.set(settings.talkativeness)
        self.nudge_talkativeness_custom_var.set("")
        self._refresh_nudge_talkativeness_display()
        self.nudge_freq_var.set(settings.scene_event_frequency)
        for key, bvar in self.nudge_bool_vars.items():
            bvar.set(getattr(settings, key))
        self.nudge_adv_vars["idle_seconds"].set(str(settings.idle_seconds))
        self.nudge_adv_vars["cooldown"].set(str(settings.cooldown))
        self.nudge_adv_vars["max_per_hour"].set(str(settings.max_per_hour))
        self.nudge_adv_vars[
            "min_scene_event_interval"
        ].set(str(settings.min_scene_event_interval))
        self._set_nudge_status(f"Channel {channel_id} kembali ke default .env.", "muted")
        self._set_nudge_save_status(
            f"✓ Override Nudge channel {channel_id} dihapus & terverifikasi di disk "
            "(kembali ke .env). Runtime: akan diterapkan otomatis tanpa restart.",
            "success",
        )
        self._refresh_nudge_status_indicator(channel_id)
        self._refresh_nudge_override_indicator(channel_id)
        self._nudge_dirty = False
        self._refresh_roleplay_dirty_label()

    def _on_talkativeness_changed(self, value: str) -> None:
        self.nudge_talkativeness_var.set(value)
        self._refresh_nudge_talkativeness_display()
        if value == "custom":
            self.nudge_talkativeness_custom_entry.focus_set()

    def _refresh_nudge_talkativeness_display(self) -> None:
        """Sinkronkan sorotan kartu, deskripsi, dan visibilitas input kustom."""
        value = self.nudge_talkativeness_var.get()
        for card_value, card in self.nudge_talkativeness_cards.items():
            active = card_value == value
            card.configure(
                bg=PALETTE["accent"] if active else PALETTE["surface_alt"],
                fg=PALETTE["white"] if active else PALETTE["text"],
            )
        self.nudge_talkativeness_desc_label.configure(
            text=self.nudge_talkativeness_descs.get(value, "")
        )
        if value == "custom":
            self.nudge_talkativeness_custom_frame.pack(fill=tk.X, pady=(8, 0))
        else:
            self.nudge_talkativeness_custom_frame.pack_forget()

    def _on_freq_changed(self, value: str) -> None:
        self.nudge_freq_var.set(value)
        self._refresh_nudge_freq_display()

    def _refresh_nudge_freq_display(self) -> None:
        """Sinkronkan sorotan kartu dan deskripsi frekuensi event adegan."""
        value = self.nudge_freq_var.get()
        for card_value, card in self.nudge_freq_cards.items():
            active = card_value == value
            card.configure(
                bg=PALETTE["accent"] if active else PALETTE["surface_alt"],
                fg=PALETTE["white"] if active else PALETTE["text"],
            )
        self.nudge_freq_desc_label.configure(
            text=self.nudge_freq_descs.get(value, "")
        )

    def _toggle_nudge_advanced(self) -> None:
        if self.nudge_adv_expanded.get():
            self.nudge_adv_content.pack_forget()
            self.nudge_adv_toggle_btn.configure(text="▶  Tampilkan Lanjutan")
            self.nudge_adv_expanded.set(False)
        else:
            self.nudge_adv_content.pack(fill=tk.X, pady=(8, 0))
            self.nudge_adv_toggle_btn.configure(text="▼  Sembunyikan Lanjutan")
            self.nudge_adv_expanded.set(True)

    def _refresh_roleplay_dirty_label(self) -> None:
        dirty = self._dialog_dirty or self._nudge_dirty
        self.roleplay_dirty_var.set(dirty)
        if dirty:
            self.roleplay_dirty_label.configure(
                text="● Perubahan belum disimpan", fg=PALETTE["warning"]
            )
        else:
            self.roleplay_dirty_label.configure(text="", fg=PALETTE["muted"])

    def _mark_dialog_dirty(self, *_args: object) -> None:
        self._dialog_dirty = True
        self._refresh_roleplay_dirty_label()

    def _mark_nudge_dirty(self, *_args: object) -> None:
        self._nudge_dirty = True
        self._refresh_roleplay_dirty_label()

    def _on_roleplay_submenu_changed(self, value: Optional[str] = None) -> None:
        """Tampilkan panel submenu yang dipilih; panel lain disembunyikan.

        Nilai widget (StringVar/BooleanVar/Entry) tidak di-reset, sehingga
        berpindah submenu tidak menghilangkan perubahan yang belum disimpan.
        """
        if value is not None:
            self.roleplay_submenu_var.set(value)
        if self.roleplay_submenu_var.get() == "dialog":
            self.roleplay_dialog_panel.pack(fill=tk.X)
            self.roleplay_nudge_panel.pack_forget()
        else:
            self.roleplay_nudge_panel.pack(fill=tk.X)
            self.roleplay_dialog_panel.pack_forget()

    def show_dashboard(self) -> None:
        self.dashboard_page.tkraise()

    def show_roleplay_page(self) -> None:
        self.dialogue_length_var.set(get_dialogue_length())
        self._refresh_length_chips()
        self._dialog_dirty = False
        self._refresh_roleplay_dirty_label()
        self.roleplay_status_var.set("")
        self._on_roleplay_submenu_changed()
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
        selected = self.dialogue_length_var.get()
        try:
            saved = set_dialogue_length(selected)
        except Exception as exc:
            self.roleplay_status_var.set(f"✗ Gagal menyimpan panjang dialog: {exc}")
            return
        # Verifikasi: baca ulang dari disk; jangan klaim berhasil hanya karena
        # fungsi save dipanggil.
        try:
            persisted = get_dialogue_length()
        except Exception as exc:
            self.roleplay_status_var.set(
                f"✗ Gagal memverifikasi penyimpanan panjang dialog: {exc}"
            )
            return
        if persisted != saved:
            self.roleplay_status_var.set(
                f"✗ Verifikasi gagal: di disk '{persisted}', bukan '{selected}'. "
                "Perubahan tidak dipastikan tersimpan."
            )
            return
        self.dialogue_length_var.set(saved)
        self._refresh_length_chips()
        self._dialog_dirty = False
        self._refresh_roleplay_dirty_label()
        label = DIALOGUE_LENGTH_LABELS.get(saved, saved).lower()
        self.roleplay_status_var.set(
            f"✓ Panjang dialog '{label}' TERSIMPAN & terverifikasi di disk. "
            f"Runtime: akan memakai nilai ini pada balasan berikutnya "
            f"(tanpa restart; belum segera)."
        )
        if self._roleplay_status_job is not None:
            try:
                self.root.after_cancel(self._roleplay_status_job)
            except Exception:
                pass
        self._roleplay_status_job = self.root.after(6000, self._clear_roleplay_status)

    # ------------------------------------------------------------------ startup

    def _start_initial(self) -> None:
        if self._closing:
            return
        self._run_operation_async("Deteksi runtime", self.manager.detect, self._on_initial_detection)

    def _on_initial_detection(self, report: DetectionReport) -> None:
        self._last_detection = report
        for warning in report.warnings:
            self.logger.warning("[DETEKSI] %s", warning)
        for conflict in report.conflicts:
            self.logger.warning("[KONFLIK] %s", conflict)
        self._refresh_runtime_active_label()
        mode = self.manager.selected_mode()
        if mode != RUNTIME_NATIVE:
            self.logger.info(
                "[STARTUP] mode %s; runtime tidak di-auto-start (gunakan Validate / Apply & Restart).",
                mode,
            )
            return
        if report.native_running:
            self.logger.info("[STARTUP] runtime Native sudah berjalan; tidak start ulang.")
            return
        if report.docker_running:
            self._set_runtime_message(
                "Native dipilih tetapi Docker sedang aktif. Gunakan Apply & Restart untuk pindah.",
                "warning",
            )
            return
        if report.conflicts:
            self._set_runtime_message(
                "Tidak auto-start: " + "; ".join(report.conflicts), "danger"
            )
            return
        self.logger.info("[STARTUP] Menjalankan runtime Native.")
        self._run_operation_async(
            "Start Native",
            lambda: self.manager.start_runtime(RUNTIME_NATIVE),
            lambda res: self._on_command_result("Start Native", res),
        )

    def _on_runtime_selected(self) -> None:
        mode = normalize_runtime_mode(self.runtime_var.get())
        label = RUNTIME_MODE_LABELS.get(mode, mode)
        self._set_runtime_message(
            f"Pilihan runtime: {label} (belum diterapkan). Klik Validate / Apply & Restart.",
            "muted",
        )
        self._refresh_runtime_active_label()

    # ------------------------------------------------------------------ operations

    def _set_runtime_message(self, text: str, color_name: str = "muted") -> None:
        clean = " ".join(str(text).split())
        if len(clean) > 260:
            clean = clean[:257] + "..."
        self.preflight_var.set(clean)
        if self.preflight_label is not None:
            color = {
                "success": PALETTE["success"],
                "warning": PALETTE["warning"],
                "danger": PALETTE["danger"],
                "muted": PALETTE["muted"],
            }.get(color_name, PALETTE["muted"])
            self.preflight_label.config(fg=color)

    def _run_operation_async(self, label: str, func, handler) -> None:
        if self._closing or self._operation_running:
            return
        self._operation_running = True
        self._set_runtime_message(f"{label}: sedang diproses...", "warning")
        self._refresh_runtime_active_label()

        def worker() -> None:
            error: Exception | None = None
            trace = ""
            result = None
            try:
                result = func()
            except Exception as exc:  # pragma: no cover - jalur defensif GUI
                error = exc
                trace = traceback.format_exc()

            def finish() -> None:
                self._operation_running = False
                if self._closing:
                    return
                if error is not None:
                    self.logger.error("[RUNTIME] %s gagal: %s\n%s", label, error, trace)
                    self._set_runtime_message(
                        f"✗ {label}: {type(error).__name__}: {error}", "danger"
                    )
                    self._refresh_runtime_active_label()
                    return
                handler(result)

            self.root.after(0, finish)

        threading.Thread(target=worker, daemon=True).start()

    def validate_runtime(self) -> None:
        if self._closing or self._operation_running:
            return
        mode = normalize_runtime_mode(self.runtime_var.get())
        label = RUNTIME_MODE_LABELS.get(mode, mode)
        self._run_operation_async(
            f"Validate {label}",
            lambda: self.manager.preflight(mode),
            lambda res, m=mode: self._on_preflight_result(m, res),
        )

    def _on_preflight_result(self, mode: str, result: PreflightResult) -> None:
        label = RUNTIME_MODE_LABELS.get(mode, mode)
        self.logger.info("[VALIDATE] %s\n%s", label, result.summary())
        if result.ok and not result.warnings:
            self._set_runtime_message(
                f"✓ Validasi {label}: OK ({len(result.checks)} pemeriksaan)", "success"
            )
            self._refresh_runtime_active_label()
            return
        if result.ok:
            details = [f"{c.name}: {c.detail}" for c in result.warnings[:2]]
            more = "" if len(result.warnings) <= 2 else f" (+{len(result.warnings) - 2})"
            self._set_runtime_message(
                f"⚠ Validasi {label} lolos dengan catatan: " + "; ".join(details) + more,
                "warning",
            )
            self._refresh_runtime_active_label()
            return
        details = [f"{c.name}: {c.detail}" for c in result.errors[:2]]
        more = "" if len(result.errors) <= 2 else f" (+{len(result.errors) - 2} error)"
        self._set_runtime_message(
            f"✗ Validasi {label} gagal: " + "; ".join(details) + more, "danger"
        )
        self._refresh_runtime_active_label()

    def apply_runtime(self) -> None:
        if self._closing or self._operation_running:
            return
        mode = normalize_runtime_mode(self.runtime_var.get())
        label = RUNTIME_MODE_LABELS.get(mode, mode)
        self._run_operation_async(
            f"Apply & Restart {label}",
            lambda: self.manager.apply_and_restart(mode),
            lambda res, l=label: self._on_command_result(f"Apply & Restart {l}", res),
        )

    def _on_command_result(self, label: str, result) -> None:
        if result.ok:
            self.logger.info("[RUNTIME] %s: %s", label, result.message)
            self._set_runtime_message(f"✓ {label}: {result.message}", "success")
            self._last_detection = None
            self._refresh_runtime_active_label()
        else:
            self.logger.warning("[RUNTIME] %s gagal: %s", label, result.message)
            self._set_runtime_message(f"✗ {label}: {result.message}", "danger")
            self._refresh_runtime_active_label()

    def restart_manual(self, idx: int) -> None:
        if self._closing or self._operation_running:
            return
        label = "API" if idx == 0 else "Bot"
        self._run_operation_async(
            f"Restart {label}",
            lambda i=idx: self.manager.restart_component(i),
            lambda res, l=label: self._on_command_result(f"Restart {l}", res),
        )

    def _refresh_runtime_active_label(self) -> None:
        if self._closing or self.runtime_active_label is None:
            return
        if self._operation_running or self.manager.is_busy():
            text = "Runtime aktif: sedang memproses..."
            color = PALETTE["warning"]
        elif self._last_detection is not None and self._last_detection.conflicts:
            text = "Runtime aktif: KONFLIK — " + self._last_detection.conflicts[0]
            color = PALETTE["danger"]
        else:
            active = self.manager.active_runtime_kind()
            if active:
                label = RUNTIME_MODE_LABELS.get(active, active)
                text = f"Runtime aktif: {label}"
                color = PALETTE["success"]
            else:
                selected = normalize_runtime_mode(self.runtime_var.get())
                selected_label = RUNTIME_MODE_LABELS.get(selected, selected)
                saved = self.manager.selected_mode()
                saved_label = RUNTIME_MODE_LABELS.get(saved, saved)
                if selected != saved:
                    text = (
                        f"Runtime aktif: tidak ada (pilihan: {selected_label}; "
                        f"mode tersimpan: {saved_label})"
                    )
                else:
                    text = f"Runtime aktif: tidak ada (pilihan: {selected_label})"
                color = PALETTE["muted"]
        self.runtime_active_var.set(text)
        self.runtime_active_label.config(fg=color)

    # ------------------------------------------------------------------ status

    def _apply_runtime_status(self, status) -> None:
        """Terapkan hasil status runtime ke widget Tk (dipanggil di main thread)."""
        components = status.components[:2]
        bridge_healthy = False
        bridge_state = STATE_UNKNOWN
        bot_state = STATE_UNKNOWN
        for idx, comp in enumerate(components):
            state = comp.state if comp.state in STATE_LABELS else STATE_UNKNOWN
            label = comp.label or CMD_CONFIGS[idx]["status_key"]
            if comp.name == "bridge":
                bridge_healthy = state == STATE_HEALTHY
                bridge_state = state
            else:
                bot_state = state
            self.status_vars[idx].set(
                f"● {label} : {STATE_LABELS.get(state, state)}"
            )
            self.status_labels[idx].config(
                fg=STATE_COLORS.get(state, PALETTE["muted"])
            )
        if bridge_healthy and not self._bridge_was_healthy:
            self._bridge_was_healthy = True
            self.root.after(500, self.check_server_health)
        elif not bridge_healthy:
            self._bridge_was_healthy = False

        detail = status.health_detail or ("OK" if status.health_ok else "FAIL")
        if bridge_state == STATE_CRASHED and bot_state == STATE_HEALTHY:
            # Bot masih online tetapi bridge crash: tampilkan eksplisit.
            detail += " (bridge crash, bot masih online)"
        self.health_var.set(f"Health : {detail}")
        if status.health_ok:
            self.health_label.config(fg=PALETTE["success"])
        elif status.overall == STATE_STARTING or "belum" in detail.lower():
            self.health_label.config(fg=PALETTE["warning"])
        elif "tidak berjalan" in detail.lower():
            self.health_label.config(fg=PALETTE["muted"])
        else:
            self.health_label.config(fg=PALETTE["danger"])

    def _refresh_runtime_status_async(self) -> None:
        """Baca poll/status runtime di worker thread agar Tk main thread tidak
        terblokir (health check bisa makan 2.5s; orphan check memanggil
        PowerShell). Hasil diterapkan lewat ``root.after``."""
        if self._closing or self._status_worker_running:
            return
        self._status_worker_running = True

        def worker() -> None:
            try:
                try:
                    self.manager.poll()
                    for level, message in self.manager.drain_events():
                        log_fn = getattr(self.logger, level, self.logger.info)
                        log_fn("%s", message)
                except Exception as exc:
                    self.logger.warning("[RUNTIME] poll error: %s", exc)
                status = None
                if not self._operation_running and not self.manager.is_busy():
                    try:
                        status = self.manager.status()
                    except Exception as exc:
                        self.logger.warning(
                            "[STATUS] gagal membaca status runtime: %s", exc
                        )
            except Exception as exc:  # pragma: no cover - defensive
                self.logger.warning("[STATUS] worker error: %s", exc)
                status = None

            def done() -> None:
                self._status_worker_running = False
                if not self._closing and status is not None:
                    self._apply_runtime_status(status)

            try:
                self.root.after(0, done)
            except Exception:  # pragma: no cover - mainloop sudah keluar
                pass

        threading.Thread(target=worker, daemon=True).start()

    def update_statuses(self) -> None:
        if self._closing:
            return
        self._refresh_runtime_status_async()
        self._refresh_runtime_active_label()
        self._status_job = self.root.after(250, self.update_statuses)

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
        mode = self.manager.display_kind()
        if mode == RUNTIME_DOCKER:
            txt.insert(tk.END, "Memuat log Docker...\n")
        elif self.log_buffers[idx]:
            txt.insert(tk.END, "".join(self.log_buffers[idx]))
            txt.see(tk.END)
        self.log_windows[idx] = win
        self.log_texts[idx] = txt
        win.protocol("WM_DELETE_WINDOW", lambda i=idx, w=win: self._close_log_window(i, w))
        if mode == RUNTIME_DOCKER:
            self._start_docker_log_refresh(idx)

    def _close_log_window(self, idx: int, win: tk.Toplevel) -> None:
        job = self._docker_log_jobs.pop(idx, None)
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
        self._docker_log_busy.pop(idx, None)
        self.log_windows.pop(idx, None)
        self.log_texts.pop(idx, None)
        try:
            if win.winfo_exists():
                win.destroy()
        except Exception:
            pass

    def _start_docker_log_refresh(self, idx: int) -> None:
        if self._closing:
            return
        win = self.log_windows.get(idx)
        if win is None or not win.winfo_exists():
            return
        if self.manager.display_kind() != RUNTIME_DOCKER:
            return
        if self._docker_log_busy.get(idx):
            return
        self._docker_log_busy[idx] = True

        def worker() -> None:
            try:
                text = self.manager.logs(idx, kind=RUNTIME_DOCKER, tail=300)
            except Exception as exc:
                text = f"[ERROR] {type(exc).__name__}: {exc}"

            def done() -> None:
                self._docker_log_busy[idx] = False
                if self._closing:
                    return
                w = self.log_windows.get(idx)
                t = self.log_texts.get(idx)
                if w is None or not w.winfo_exists() or t is None or not t.winfo_exists():
                    return
                t.delete("1.0", tk.END)
                t.insert(tk.END, text)
                t.see(tk.END)
                if self.manager.display_kind() == RUNTIME_DOCKER:
                    job = self.root.after(
                        3000, lambda i=idx: self._start_docker_log_refresh(i)
                    )
                    self._docker_log_jobs[idx] = job

            self.root.after(0, done)

        threading.Thread(target=worker, daemon=True).start()

    def flush_queues(self) -> None:
        if self._closing:
            return

        try:
            drained = self.manager.drain_native_lines()
        except Exception as exc:
            self.logger.warning("[LOG] gagal membaca output native: %s", exc)
            drained = {}

        for idx in (0, 1):
            lines_to_insert = drained.get(idx, [])
            if not lines_to_insert:
                continue
            for line in lines_to_insert:
                self.logger.info("[CMD%d] %s", idx + 1, line.rstrip("\n"))

            buf = self.log_buffers[idx]
            buf.extend(lines_to_insert)
            if len(buf) > MAX_LOG_LINES:
                del buf[: len(buf) - MAX_LOG_LINES]

            txt = self.log_texts.get(idx)
            if (
                txt is not None
                and txt.winfo_exists()
                and self.manager.display_kind() != RUNTIME_DOCKER
            ):
                txt.insert(tk.END, "".join(lines_to_insert))
                line_count = int(txt.index("end-1c").split(".")[0])
                if line_count > MAX_LOG_LINES:
                    excess = line_count - MAX_LOG_LINES
                    txt.delete("1.0", f"{excess + 1}.0")
                txt.see(tk.END)

        self._flush_job = self.root.after(100, self.flush_queues)

    # ------------------------------------------------------------------ health

    def check_server_health(self) -> None:
        if self._closing or self._health_check_running:
            # Cek sebelumnya masih berjalan; jangan spawn worker baru.
            return
        self._health_check_running = True
        self.health_var.set("Health : mengecek...")
        self.health_label.config(fg=STATE_COLORS["processed"])
        threading.Thread(target=self._health_worker, daemon=True).start()

    def _health_worker(self) -> None:
        ok, detail, _data = check_health(HEALTH_URL, PERCHANCE_BEARER_TOKEN, timeout=2.5)
        msg = f"Health : {detail}"
        if ok:
            color = STATE_COLORS["connected"]
        elif detail.lower().startswith("belum siap"):
            # Bridge menjawab tetapi belum siap (mis. ready=False).
            color = STATE_COLORS["processed"]
        else:
            color = STATE_COLORS["disconnect"]

        def done() -> None:
            self._health_check_running = False
            self._apply_health_result(msg, color)

        if not self._closing:
            try:
                self.root.after(0, done)
            except Exception:  # pragma: no cover - mainloop sudah keluar
                pass
        else:
            self._health_check_running = False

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
        jobs = [self._flush_job, self._status_job, self._roleplay_status_job]
        jobs.extend(self._docker_log_jobs.values())
        for job in jobs:
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except Exception:
                    pass
        self._docker_log_jobs.clear()

        for idx, cfg in enumerate(CMD_CONFIGS):
            if idx >= len(self.status_vars):
                break
            key = cfg["status_key"]
            self.status_vars[idx].set(f"● {key} : {STATE_LABELS['disconnect']}")
            self.status_labels[idx].config(fg=STATE_COLORS["disconnect"])

        # stop_all bisa memblokir (taskkill + poll port); jalankan di worker
        # agar jendela GUI tetap responsif sampai proses selesai.
        def worker() -> None:
            if self._operation_running:
                self.logger.warning(
                    "[SHUTDOWN] operasi runtime GUI masih berjalan; runtime tidak dihentikan otomatis."
                )
            else:
                try:
                    result = self.manager.stop_all(wait_timeout=2.0)
                    if result.ok:
                        self.logger.info("[SHUTDOWN] %s", result.message)
                    else:
                        self.logger.warning("[SHUTDOWN] %s", result.message)
                except Exception as exc:
                    self.logger.warning("[SHUTDOWN] gagal stop runtime: %s", exc)
            self._finish_shutdown()

        self._shutdown_thread = threading.Thread(target=worker, daemon=True)
        self._shutdown_thread.start()

    def _finish_shutdown(self) -> None:
        def finish() -> None:
            for win in list(self.log_windows.values()):
                try:
                    if win is not None and win.winfo_exists():
                        win.destroy()
                except Exception:
                    pass
            self.log_windows.clear()
            self.log_texts.clear()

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

        try:
            self.root.after(0, finish)
        except Exception:
            # Mainloop sudah keluar; selesaikan cleanup langsung.
            finish()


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
