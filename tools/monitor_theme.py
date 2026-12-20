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


def make_scrollable(
    parent: tk.Misc,
) -> tuple[tk.Canvas, tk.Scrollbar, tk.Frame]:
    """Buat area scrollable (canvas + scrollbar + mouse wheel) dengan inner frame.

    Konten ditempatkan di inner_frame yang dikembalikan; scrollbar vertikal
    muncul saat konten melebihi viewport. Mendukung mouse wheel Windows
    (<MouseWheel>) dan Linux (<Button-4>/<Button-5>).

    Mengembalikan (canvas, scrollbar, inner_frame).
    """
    canvas = tk.Canvas(
        parent,
        bg=PALETTE["bg"],
        highlightthickness=0,
        bd=0,
    )
    scrollbar = tk.Scrollbar(
        parent,
        orient=tk.VERTICAL,
        command=canvas.yview,
        bg=PALETTE["surface"],
        troughcolor=PALETTE["bg"],
        activebackground=PALETTE["border"],
        width=14,
    )
    canvas.configure(yscrollcommand=scrollbar.set)

    # Scrollbar kanan, canvas mengisi sisa ruang (hanya pack pada parent).
    scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
    canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

    inner = tk.Frame(canvas, bg=PALETTE["bg"])
    window_id = canvas.create_window((0, 0), window=inner, anchor="nw")

    def _update_scroll_region(_event=None) -> None:
        region = canvas.bbox("all")
        if region:
            canvas.configure(scrollregion=region)
        # Rekangka lebar inner agar menyebar ke lebar canvas, sehingga konten
        # dalamnya (label dengan wraplength) baru akan wrap dengan benar.
        try:
            canvas.itemconfig(window_id, width=canvas.winfo_width())
        except tk.TclError:
            pass

    def _on_mouse_wheel(event: Any) -> None:
        if event.num == 4:
            canvas.yview_scroll(-1, "units")
        elif event.num == 5:
            canvas.yview_scroll(1, "units")
        else:
            canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    # Scroll region diperbarui saat canvas atau isinya berubah ukuran.
    canvas.bind("<Configure>", lambda _e: _update_scroll_region())
    inner.bind("<Configure>", lambda _e: _update_scroll_region())
    # Mouse wheel pada canvas dan inner agar scroll bekerja di mana kursor ada.
    canvas.bind("<MouseWheel>", _on_mouse_wheel)
    canvas.bind("<Button-4>", _on_mouse_wheel)
    canvas.bind("<Button-5>", _on_mouse_wheel)
    inner.bind("<MouseWheel>", _on_mouse_wheel)
    inner.bind("<Button-4>", _on_mouse_wheel)
    inner.bind("<Button-5>", _on_mouse_wheel)

    return canvas, scrollbar, inner


def make_segmented_control(
    parent: tk.Misc,
    options: list[dict[str, str]],
    selected: str,
    on_select: Callable[[str], None],
) -> tk.Frame:
    """Buat segmen kartu pilihan (segmented control) dengan aksen magenta.

    Setiap opsi menjadi tombol kartu; opsi yang sedang dipilih diberi latar
    accent dan teks putih, yang lainnya surface_alt. Klik suatu kartu
    memanggil on_select(value) lalu menyegarkan sorotan semua kartu.

    Mengembalikan frame yang berisi kartu-kartu opsi.
    """
    frame = tk.Frame(parent, bg=PALETTE["surface"])
    cards: list[tk.Button] = []
    values: dict[tk.Button, str] = {}

    def apply(value: str) -> None:
        on_select(value)
        for card in cards:
            if values[card] == value:
                card.configure(bg=PALETTE["accent"], fg=PALETTE["white"])
            else:
                card.configure(bg=PALETTE["surface_alt"], fg=PALETTE["text"])

    for opt in options:
        value = opt["value"]
        label = opt.get("label", value)
        card = tk.Button(
            frame,
            text=label,
            command=lambda v=value: apply(v),
            bg=PALETTE["accent"] if value == selected else PALETTE["surface_alt"],
            fg=PALETTE["white"] if value == selected else PALETTE["text"],
            relief="flat",
            bd=0,
            highlightthickness=0,
            cursor="hand2",
            font=(FONT_FAMILY, 9, "bold"),
            padx=14,
            pady=10,
        )
        values[card] = value
        cards.append(card)
        card.pack(side=tk.LEFT, padx=4, pady=4, fill=tk.X, expand=True)

    # Ekspos kartu agar pemanggil dapat menyegarkan sorotan dari luar
    # (mis. ketika variabel variabel berubah melalui show_roleplay_page).
    frame.segmented_cards = cards
    return frame
