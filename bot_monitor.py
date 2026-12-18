import os
import queue
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
BRIDGE_DIR = BASE_DIR / "bridge"


def resolve_python_exe() -> str:
    env_py = os.environ.get("BOT_PYTHON_EXE")
    if env_py and Path(env_py).exists():
        return env_py
    default_py = r"C:\SoftwareTambahanGw\Phyton\python.exe"
    if Path(default_py).exists():
        return default_py
    return shutil.which("python") or sys.executable


PY_EXE = resolve_python_exe()

STATE_COLORS = {
    "disconnect": "#dc2626",  # merah
    "processed": "#d97706",   # kuning/oranye
    "connected": "#16a34a",   # hijau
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


class BotMonitorGUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Bot Monitor")
        self.root.geometry("310x245")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)

        self.procs: list[subprocess.Popen] = []
        self.queues: list[queue.Queue[str]] = []
        self.log_windows: dict[int, tk.Toplevel] = {}
        self.log_texts: dict[int, tk.Text] = {}
        self.status_vars: list[tk.StringVar] = []
        self.status_labels: list[tk.Label] = []
        self.states: list[str] = []
        self._closing = False
        self._flush_job: str | None = None
        self._status_job: str | None = None

        status_frame = tk.Frame(root)
        status_frame.pack(pady=(10, 4))

        for cfg in CMD_CONFIGS:
            key = cfg["status_key"]
            self.states.append("processed")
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

        tk.Label(root, text="Kontrol Proses (Hidden CMD)", font=("Segoe UI", 9, "bold")).pack(pady=(6, 4))

        creation_flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        child_env = os.environ.copy()
        child_env["PYTHONUNBUFFERED"] = "1"

        for idx, cfg in enumerate(CMD_CONFIGS):
            q: queue.Queue[str] = queue.Queue()
            self.queues.append(q)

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
            self.procs.append(proc)

            threading.Thread(target=self._reader_thread, args=(proc, q), daemon=True).start()

            tk.Button(
                root,
                text=f"Cek {cfg['label']}",
                width=26,
                command=lambda i=idx, title=cfg["label"]: self.open_cmd_view(i, title),
            ).pack(pady=3)

        self._flush_job = self.root.after(100, self.flush_queues)
        self._status_job = self.root.after(200, self.update_statuses)

        tk.Button(
            root,
            text="Terminate Semua",
            width=26,
            bg="#b91c1c",
            fg="white",
            command=self.terminate_all,
        ).pack(pady=(10, 6))

        self.root.protocol("WM_DELETE_WINDOW", self.terminate_all)

    def _reader_thread(self, proc: subprocess.Popen, q: queue.Queue[str]):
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

    def _set_state(self, idx: int, state: str):
        if self._closing:
            return
        self.states[idx] = state
        key = CMD_CONFIGS[idx]["status_key"]
        self.status_vars[idx].set(f"{key} : {state}")
        self.status_labels[idx].config(fg=STATE_COLORS[state])

    def _inspect_line_for_ready(self, idx: int, line: str):
        if self.states[idx] == "connected":
            return
        markers = CMD_CONFIGS[idx].get("ready_markers", ())
        if any(marker in line for marker in markers):
            self._set_state(idx, "connected")

    def open_cmd_view(self, idx: int, title: str):
        win = self.log_windows.get(idx)
        if win is not None and win.winfo_exists():
            win.deiconify()
            win.lift()
            return

        win = tk.Toplevel(self.root)
        win.title(title)
        win.geometry("680x380")

        txt = tk.Text(win, bg="#0f172a", fg="#e2e8f0", insertbackground="white", font=("Consolas", 9))
        txt.pack(fill=tk.BOTH, expand=True)
        self.log_windows[idx] = win
        self.log_texts[idx] = txt

    def update_statuses(self):
        if self._closing:
            return

        for idx, proc in enumerate(self.procs):
            if proc.poll() is not None:
                if self.states[idx] != "disconnect":
                    self._set_state(idx, "disconnect")
            elif self.states[idx] == "disconnect":
                self._set_state(idx, "processed")

        self._status_job = self.root.after(250, self.update_statuses)

    def flush_queues(self):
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
                lines_to_insert.append(line)

            txt = self.log_texts.get(idx)
            if lines_to_insert and txt is not None and txt.winfo_exists():
                txt.insert(tk.END, "".join(lines_to_insert))
                line_count = int(txt.index("end-1c").split(".")[0])
                if line_count > MAX_LOG_LINES:
                    excess = line_count - MAX_LOG_LINES
                    txt.delete("1.0", f"{excess + 1}.0")
                txt.see(tk.END)

        self._flush_job = self.root.after(100, self.flush_queues)

    def terminate_all(self):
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
            if proc.poll() is None:
                try:
                    subprocess.run(
                        ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                        check=False,
                    )
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass

        for win in list(self.log_windows.values()):
            try:
                if win is not None and win.winfo_exists():
                    win.destroy()
            except Exception:
                pass

        try:
            self.root.destroy()
        except Exception:
            pass


if __name__ == "__main__":
    app_root = tk.Tk()
    BotMonitorGUI(app_root)
    app_root.mainloop()