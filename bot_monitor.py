import subprocess
import tkinter as tk
from pathlib import Path

PY_EXE = r"C:\SoftwareTambahanGw\Phyton\python.exe"
BASE_DIR = Path(__file__).resolve().parent
BRIDGE_DIR = BASE_DIR / "bridge"

CMD_CONFIGS = [
    {
        "label": "CMD 1 (Perchance API)",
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
        "cwd": BASE_DIR,
        "cmd": [PY_EXE, "-u", "main.py"],
    },
]


class BotMonitorGUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Bot Monitor")
        self.root.geometry("280x195")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)

        self.procs: list[subprocess.Popen] = []
        self.log_windows: dict[int, tk.Toplevel] = {}
        self.log_texts: dict[int, tk.Text] = {}

        tk.Label(root, text="Kontrol Proses (Hidden CMD)", font=("Segoe UI", 10, "bold")).pack(pady=(12, 8))

        creation_flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP

        for idx, cfg in enumerate(CMD_CONFIGS):
            proc = subprocess.Popen(
                cfg["cmd"],
                cwd=str(cfg.get("cwd", BASE_DIR)),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creation_flags,
            )
            self.procs.append(proc)
            tk.Button(
                root,
                text=f"Cek {cfg['label']}",
                width=24,
                command=lambda i=idx, title=cfg["label"]: self.open_cmd_view(i, title),
            ).pack(pady=3)
            self.root.after(100, lambda i=idx: self.poll_output(i))

        tk.Button(
            root,
            text="Terminate Semua",
            width=24,
            bg="#b91c1c",
            fg="white",
            command=self.terminate_all,
        ).pack(pady=(10, 6))

        self.root.protocol("WM_DELETE_WINDOW", self.terminate_all)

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

    def poll_output(self, idx: int):
        proc = self.procs[idx]
        if proc.stdout is not None:
            for _ in range(50):
                line = proc.stdout.readline()
                if not line:
                    break
                txt = self.log_texts.get(idx)
                if txt is not None and txt.winfo_exists():
                    txt.insert(tk.END, line)
                    txt.see(tk.END)

        if proc.poll() is None:
            self.root.after(120, lambda: self.poll_output(idx))
        else:
            # Flush sisa output setelah proses selesai/dihentikan
            if proc.stdout is not None:
                rem = proc.stdout.read()
                txt = self.log_texts.get(idx)
                if rem and txt is not None and txt.winfo_exists():
                    txt.insert(tk.END, rem)
                    txt.see(tk.END)

    def terminate_all(self):
        for proc in self.procs:
            if proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=2)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
        self.root.destroy()


if __name__ == "__main__":
    app_root = tk.Tk()
    BotMonitorGUI(app_root)
    app_root.mainloop()