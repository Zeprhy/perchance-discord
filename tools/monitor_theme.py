from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from typing import Any, Callable

PALETTE: dict[str, str] = {
    "bg": "#F6EFE6",
    "surface": "#FFF9F2",
    "surface_alt": "#F0E4D7",
    "text": "#3F3833",
    "muted": "#8C7B6B",
    "accent": "#C96F4A",
    "accent_hover": "#B85B39",
    "accent_soft": "#F3D8C9",
    "success": "#6F8F72",
    "warning": "#D6A24A",
    "danger": "#B85C4A",
    "danger_hover": "#A24B3C",
    "border": "#E4D6C7",
    "log_bg": "#2E2925",
    "log_fg": "#F3E9DE",
    "white": "#FFFFFF",
}

FONT_FAMILY = "Segoe UI"


def apply_theme(root: tk.Misc) -> None:
    """Pasang font default yang nyaman dan background warm."""
    try:
        root.configure(bg=PALETTE["bg"])
    except tk.TclError:
        pass
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(family=FONT_FAMILY, size=10)
        except tk.TclError:
            pass


def make_card(parent: tk.Misc) -> tk.Frame:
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
            PALETTE["accent_soft"],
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
        "padx": 12,
        "pady": 9,
    }
    options.update(kwargs)
    return tk.Button(parent, **options)
