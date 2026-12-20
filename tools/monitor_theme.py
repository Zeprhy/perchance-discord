"""Tema visual Bot Monitor: palet magenta gelap ala Discord (modern, gelap, premium)."""
from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from typing import Any, Callable

# Palet magenta gelap — inspirasi Discord (latar gelap, aksen magenta premium).
PALETTE: dict[str, str] = {
    # Latar belakang utama (gelap hampir hitam dengan nuansa magenta).
    "bg": "#1e1a26",
    # Kartu/panel (sedikit lebih terang dari bg).
    "surface": "#272131",
    # Latar input / elemen dalam kartu.
    "surface_alt": "#2e273c",
    # Teks utama (putih kehaban, tidak mentah).
    "text": "#e8e4ee",
    # Teks sekunder / kabur.
    "muted": "#a79bb2",
    # Aksen magenta utama (tombol utama, pilih aktif).
    "accent": "#a855f7",
    # Aksen saat hover (magenta lebih terang).
    "accent_hover": "#c084fc",
    # Aksen lembut (badge / indikator aktif redup).
    "accent_soft": "#4c1d95",
    # Sukses (hijau emerald agar kontras dengan magenta).
    "success": "#34d399",
    # Peringatan (kuning amber).
    "warning": "#fbbf24",
    # Bahaya (pink/magenta cerah).
    "danger": "#f472b6",
    "danger_hover": "#fb7185",
    # Garis tepi halus (magenta gelap redup).
    "border": "#432c5b",
    # Latar jendela log.
    "log_bg": "#15111c",
    # Teks log.
    "log_fg": "#d8b4fe",
    # Putih murni.
    "white": "#ffffff",
}

FONT_FAMILY = "Segoe UI"


def apply_theme(root: tk.Misc) -> None:
    """Pasang font default dan background gelap magenta pada root."""
    try:
        root.configure(bg=PALETTE["bg"])
    except tk.TclError:
        pass
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(family=FONT_FAMILY, size=10)
        except tk.TclError:
            pass


def _bind_hover(button: tk.Button, normal_bg: str, hover_bg: str) -> None:
    """Tambahkan efek hover magenta pada tombol (tanpa ttk agar konsisten)."""
    def on_enter(_event: Any) -> None:
        button.configure(bg=hover_bg)

    def on_leave(_event: Any) -> None:
        button.configure(bg=normal_bg)

    button.bind("<Enter>", on_enter)
    button.bind("<Leave>", on_leave)


def make_card(parent: tk.Misc) -> tk.Frame:
    """Kartu modern dengan border halus dan latar surface."""
    return tk.Frame(
        parent,
        bg=PALETTE["surface"],
        highlightbackground=PALETTE["border"],
        highlightthickness=1,
        bd=0,
    )


def make_button(
    parent: tk.Misc,
    text: str,
    command: Callable[[], Any],
    *,
    variant: str = "secondary",
    **kwargs: Any,
) -> tk.Button:
    styles = {
        "primary": (
            PALETTE["accent"],
            PALETTE["white"],
            PALETTE["accent_hover"],
        ),
        "secondary": (
            PALETTE["surface_alt"],
            PALETTE["text"],
            PALETTE["border"],
        ),
        "ghost": (
            PALETTE["bg"],
            PALETTE["accent"],
            PALETTE["accent_hover"],
        ),
        "danger": (
            PALETTE["danger"],
            PALETTE["white"],
            PALETTE["danger_hover"],
        ),
    }
    bg, fg, active = styles.get(variant, styles["secondary"])
    options: dict[str, Any] = {
        "text": text,
        "command": command,
        "bg": bg,
        "fg": fg,
        "activebackground": active,
        "activeforeground": fg,
        "relief": "flat",
        "bd": 0,
        "highlightthickness": 1,
        "highlightbackground": PALETTE["border"] if variant == "secondary" else bg,
        "highlightcolor": PALETTE["border"] if variant == "secondary" else bg,
        "cursor": "hand2",
        "font": (FONT_FAMILY, 9, "bold"),
        "padx": 14,
        "pady": 10,
    }
    options.update(kwargs)
    button = tk.Button(parent, **options)
    # Efek hover magenta halus.
    _bind_hover(button, bg, active)
    return button
