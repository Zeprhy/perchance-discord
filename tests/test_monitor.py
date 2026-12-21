from datetime import datetime

import tkinter as tk

from tools import monitor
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
)


def test_monitor_log_path_is_dated():
    path = monitor.monitor_log_path(datetime(2026, 12, 18, 9, 30))
    assert path == monitor.LOGS_DIR / "monitor-20261218.log"


def test_monitor_health_request_uses_bearer_token(monkeypatch):
    monkeypatch.setattr(monitor, "PERCHANCE_BEARER_TOKEN", "rahasia")
    request = monitor.build_health_request()
    assert request.full_url == monitor.HEALTH_URL
    assert request.get_header("Authorization") == "Bearer rahasia"


def test_monitor_health_request_without_token(monkeypatch):
    monkeypatch.setattr(monitor, "PERCHANCE_BEARER_TOKEN", "")
    request = monitor.build_health_request()
    assert request.get_header("Authorization") is None


def test_monitor_state_labels_lengkap_untuk_semua_state_runtime():
    # _apply_runtime_status memakai STATE_LABELS/STATE_COLORS; state baru dari
    # Phase 5 harus punya label + warna agar GUI tidak menampilkan mentahan.
    for state in (
        STATE_HEALTHY,
        STATE_STARTING,
        STATE_DEGRADED,
        STATE_ERROR,
        STATE_STOPPED,
        STATE_UNKNOWN,
        STATE_CRASHED,
        STATE_RECOVERY,
        STATE_BRIDGE_UNAVAILABLE,
    ):
        assert state in monitor.STATE_LABELS, f"label hilang untuk {state}"
        assert state in monitor.STATE_COLORS, f"warna hilang untuk {state}"
        assert monitor.STATE_LABELS[state]
    assert monitor.STATE_LABELS[STATE_CRASHED] == "crash"
    assert monitor.STATE_LABELS[STATE_RECOVERY] == "pulih otomatis"
    assert monitor.STATE_LABELS[STATE_BRIDGE_UNAVAILABLE] == "bridge putus"


def test_monitor_nudge_symbols_tersedia():
    assert hasattr(monitor, "NudgeSettingsStore")
    assert hasattr(monitor, "NudgeSettings")


def _make_gui(tmp_path, monkeypatch):
    """Buat BotMonitorGUI dengan nudge_store menunjuk ke path temp."""
    root = tk.Tk()
    root.withdraw()
    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    gui = monitor.BotMonitorGUI(root)
    return root, gui


def test_monitor_nudge_save_load_reset_roundtrip(tmp_path, monkeypatch):
    root, gui = _make_gui(tmp_path, monkeypatch)
    try:
        gui.nudge_channel_var.set("11111")
        gui.nudge_talkativeness_var.set("very_talkative")
        gui.nudge_freq_var.set("frequent")
        for key in (
            "allow_character_to_character",
            "allow_character_to_user",
            "allow_solo_activity",
            "allow_random_scene_events",
        ):
            gui.nudge_bool_vars[key].set(True)
        gui.nudge_adv_vars["idle_seconds"].set("120")
        gui.nudge_adv_vars["cooldown"].set("200")
        gui.nudge_adv_vars["max_per_hour"].set("2")
        gui.nudge_adv_vars["min_scene_event_interval"].set("45")
        gui._save_nudge_settings()
        # Memuat kembali harus mencerminkan yang disimpan.
        gui._load_nudge_settings()
        assert gui.nudge_talkativeness_var.get() == "very_talkative"
        assert gui.nudge_freq_var.get() == "frequent"
        assert gui.nudge_adv_vars["idle_seconds"].get() == "120.0"
        assert gui.nudge_bool_vars["allow_character_to_character"].get() is True
        # Reset kembali ke default.
        gui._reset_nudge_settings()
        assert gui.nudge_talkativeness_var.get() == "balanced"
        assert gui.nudge_freq_var.get() == "occasional"
    finally:
        root.destroy()


def test_monitor_nudge_custom_talkativeness_simpan_dan_validasi(tmp_path, monkeypatch):
    root, gui = _make_gui(tmp_path, monkeypatch)
    try:
        gui.nudge_channel_var.set("22222")
        gui.nudge_talkativeness_var.set("custom")
        gui.nudge_talkativeness_custom_var.set("70")
        gui.nudge_adv_vars["idle_seconds"].set("180")
        gui.nudge_adv_vars["cooldown"].set("300")
        gui.nudge_adv_vars["max_per_hour"].set("3")
        gui.nudge_adv_vars["min_scene_event_interval"].set("60")
        gui._save_nudge_settings()
        gui._load_nudge_settings()
        assert gui.nudge_talkativeness_var.get() == "custom"
        assert gui.nudge_talkativeness_custom_var.get() == "70"

        # Nilai di luar 0-100 ditolak, settings tidak berubah.
        gui.nudge_talkativeness_custom_var.set("150")
        gui._save_nudge_settings()
        gui._load_nudge_settings()
        assert gui.nudge_talkativeness_custom_var.get() == "70"
    finally:
        root.destroy()


def test_make_scrollable_returns_canvas_scrollbar_inner():
    from tools import monitor_theme

    root = tk.Tk()
    root.withdraw()
    canvas, scrollbar, inner = monitor_theme.make_scrollable(root)
    assert isinstance(canvas, tk.Canvas)
    assert isinstance(scrollbar, tk.Scrollbar)
    assert isinstance(inner, tk.Frame)
    assert inner.winfo_parent() == str(canvas)
    root.destroy()


def test_segmented_control_highlights_selected_and_calls_callback():
    from tools import monitor_theme

    root = tk.Tk()
    root.withdraw()
    calls = []

    def on_select(value):
        calls.append(value)

    frame = monitor_theme.make_segmented_control(
        root,
        [{"value": "a", "label": "A"}, {"value": "b", "label": "B"}],
        selected="a",
        on_select=on_select,
    )
    cards = [w for w in frame.winfo_children() if isinstance(w, tk.Button)]
    assert len(cards) == 2
    cards[1].invoke()
    assert calls == ["b"]
    assert cards[0].cget("bg") != monitor_theme.PALETTE["accent"]
    assert cards[1].cget("bg") == monitor_theme.PALETTE["accent"]
    root.destroy()


def test_roleplay_page_dialog_segmented_control_wired(monkeypatch, tmp_path):
    from tools import monitor

    root = tk.Tk()
    root.withdraw()
    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    gui = monitor.BotMonitorGUI(root)
    try:
        assert len(gui.length_buttons) == 3
        assert set(gui.length_buttons) == {"short", "medium", "long"}
        for value, btn in gui.length_buttons.items():
            assert isinstance(btn, tk.Button)
            assert btn.cget("text") == monitor.DIALOGUE_LENGTH_LABELS[value]
        assert hasattr(gui, "save_roleplay_settings")
    finally:
        root.destroy()


def test_roleplay_submenu_switches_visible_panel(monkeypatch, tmp_path):
    from tools import monitor

    root = tk.Tk()
    root.withdraw()
    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    gui = monitor.BotMonitorGUI(root)
    try:
        assert hasattr(gui, "roleplay_submenu_var")
        assert gui.roleplay_submenu_var.get() == "dialog"
        # winfo_viewable hanya valid bila root terpetakan berukuran nyata;
        # set geometry + deiconify sementara agar visibilitas panel diuji.
        root.geometry("900x700")
        root.deiconify()
        root.update()

        gui.roleplay_submenu_var.set("nudge")
        gui._on_roleplay_submenu_changed()
        root.update()
        assert not gui.roleplay_dialog_panel.winfo_viewable()
        assert gui.roleplay_nudge_panel.winfo_viewable()

        gui.roleplay_submenu_var.set("dialog")
        gui._on_roleplay_submenu_changed()
        root.update()
        assert gui.roleplay_dialog_panel.winfo_viewable()
        assert not gui.roleplay_nudge_panel.winfo_viewable()
    finally:
        root.destroy()


def test_roleplay_submenu_switch_does_not_duplicate_widgets(monkeypatch, tmp_path):
    from tools import monitor

    root = tk.Tk()
    root.withdraw()
    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    gui = monitor.BotMonitorGUI(root)
    try:
        assert len(gui.length_buttons) == 3
        assert len(gui.nudge_bool_vars) == 4
        assert len(gui.nudge_adv_vars) == 4
        assert len(gui.roleplay_dialog_panel.winfo_children()) == 1
        assert len(gui.roleplay_nudge_panel.winfo_children()) == 1

        for _ in range(3):
            gui.roleplay_submenu_var.set("nudge")
            gui._on_roleplay_submenu_changed()
            gui.roleplay_submenu_var.set("dialog")
            gui._on_roleplay_submenu_changed()

        # Berpindah berulang kali tidak boleh membuat duplikasi widget/handler.
        assert len(gui.length_buttons) == 3
        assert len(gui.nudge_bool_vars) == 4
        assert len(gui.nudge_adv_vars) == 4
        assert len(gui.roleplay_dialog_panel.winfo_children()) == 1
        assert len(gui.roleplay_nudge_panel.winfo_children()) == 1
    finally:
        root.destroy()


def test_roleplay_submenu_preserves_values(monkeypatch, tmp_path):
    from tools import monitor

    root = tk.Tk()
    root.withdraw()
    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    gui = monitor.BotMonitorGUI(root)
    try:
        gui.dialogue_length_var.set("long")
        gui.roleplay_submenu_var.set("nudge")
        gui._on_roleplay_submenu_changed()
        gui.roleplay_submenu_var.set("dialog")
        gui._on_roleplay_submenu_changed()
        assert gui.dialogue_length_var.get() == "long"
    finally:
        root.destroy()


def test_roleplay_dirty_indicator_tracks_unsaved_changes(monkeypatch, tmp_path):
    from tools import monitor

    root = tk.Tk()
    root.withdraw()
    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    gui = monitor.BotMonitorGUI(root)
    try:
        assert gui.roleplay_dirty_label.cget("text") == ""

        # Ubah nudge → indikator menandai belum disimpan.
        gui.nudge_talkativeness_var.set("talkative")
        assert "belum disimpan" in gui.roleplay_dirty_label.cget("text").lower()

        # Simpan nudge → indikator bersih.
        gui.nudge_channel_var.set("11111")
        gui._save_nudge_settings()
        assert gui.roleplay_dirty_label.cget("text") == ""

        # Ubah dialog → indikator menandai lagi.
        gui.dialogue_length_var.set("long")
        assert "belum disimpan" in gui.roleplay_dirty_label.cget("text").lower()

        # Simpan dialog → bersih.
        gui.save_roleplay_settings()
        assert gui.roleplay_dirty_label.cget("text") == ""

        # Reset nudge → bersih (override dibuang).
        gui.nudge_talkativeness_var.set("silent")
        assert "belum disimpan" in gui.roleplay_dirty_label.cget("text").lower()
        gui._reset_nudge_settings()
        assert gui.roleplay_dirty_label.cget("text") == ""
    finally:
        root.destroy()


def test_nudge_channel_config_renders_with_indicator(monkeypatch, tmp_path):
    from tools import monitor

    root = tk.Tk()
    root.withdraw()
    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    gui = monitor.BotMonitorGUI(root)
    try:
        assert gui.nudge_channel_var is not None
        assert hasattr(gui, "nudge_override_indicator")
        assert isinstance(gui.nudge_widgets.get("chan_entry"), tk.Entry)
    finally:
        root.destroy()


def test_nudge_main_toggle_is_compact_and_changes_label(monkeypatch, tmp_path):
    from tools import monitor

    root = tk.Tk()
    root.withdraw()
    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    gui = monitor.BotMonitorGUI(root)
    try:
        gui.nudge_channel_var.set("11111")
        gui._toggle_nudge_enabled()
        text = gui.nudge_toggle_btn.cget("text")
        assert "Nudge" in text
        # Tombol bersesuaikan konten (kompak), lebarnya lebih dari nol.
        assert gui.nudge_toggle_btn.winfo_width() > 0
    finally:
        root.destroy()


def test_nudge_talkativeness_six_cards_and_custom_conditional(monkeypatch, tmp_path):
    from tools import monitor

    root = tk.Tk()
    root.withdraw()
    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    gui = monitor.BotMonitorGUI(root)
    try:
        assert gui.nudge_talkativeness_var.get() in (
            "silent",
            "shy",
            "balanced",
            "talkative",
            "very_talkative",
            "custom",
        )
        assert len(gui.nudge_talkativeness_cards) == 6
        # Input kustom disembunyikan secara default.
        assert gui.nudge_talkativeness_custom_var.get() == ""
    finally:
        root.destroy()


def test_nudge_scene_event_four_cards_preserve_enum(monkeypatch, tmp_path):
    from tools import monitor
    from core.nudge_settings import SCENE_EVENT_FREQUENCY_CHANCE

    root = tk.Tk()
    root.withdraw()
    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    gui = monitor.BotMonitorGUI(root)
    try:
        assert gui.nudge_freq_var.get() in SCENE_EVENT_FREQUENCY_CHANCE
        assert len(gui.nudge_freq_cards) == 4
    finally:
        root.destroy()


def test_nudge_interaction_behavior_grid_has_four_toggles(monkeypatch, tmp_path):
    from tools import monitor

    root = tk.Tk()
    root.withdraw()
    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    gui = monitor.BotMonitorGUI(root)
    try:
        assert len(gui.nudge_bool_vars) == 4
        assert set(gui.nudge_bool_vars) == {
            "allow_character_to_character",
            "allow_character_to_user",
            "allow_solo_activity",
            "allow_random_scene_events",
        }
        assert len(gui.nudge_bool_cells) == 4
        for key, var in gui.nudge_bool_vars.items():
            assert isinstance(var, tk.BooleanVar)
            assert var.get() is True
    finally:
        root.destroy()


def test_nudge_advanced_collapsible_has_four_inputs(monkeypatch, tmp_path):
    from tools import monitor

    root = tk.Tk()
    root.withdraw()
    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    gui = monitor.BotMonitorGUI(root)
    try:
        assert len(gui.nudge_adv_vars) == 4
        assert set(gui.nudge_adv_vars) == {
            "idle_seconds",
            "cooldown",
            "max_per_hour",
            "min_scene_event_interval",
        }
    finally:
        root.destroy()


def test_nudge_action_area_has_save_reset_and_status(monkeypatch, tmp_path):
    from tools import monitor

    root = tk.Tk()
    root.withdraw()
    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    gui = monitor.BotMonitorGUI(root)
    try:
        assert gui.nudge_status_var is not None
        assert gui.nudge_status_label is not None
    finally:
        root.destroy()


def test_roleplay_page_responsive_on_configure(monkeypatch, tmp_path):
    from tools import monitor

    root = tk.Tk()
    root.withdraw()
    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    gui = monitor.BotMonitorGUI(root)
    try:
        # Memicu configure untuk memastikan binding wraplength/grid
        # dan scrollable canvas tidak gagal saat di-resize.
        gui.roleplay_page.update_idletasks()
        gui.root.update_idletasks()
        assert gui.roleplay_page.winfo_children()
    finally:
        root.destroy()


def test_nudge_status_indicator_sinkron_dengan_enabled(monkeypatch, tmp_path):
    from tools import monitor

    root = tk.Tk()
    root.withdraw()
    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    gui = monitor.BotMonitorGUI(root)
    try:
        gui.nudge_channel_var.set("11111")
        settings = gui.nudge_store.get(11111)
        settings.enabled = True
        gui.nudge_store.set(11111, settings)
        gui._refresh_nudge_status_indicator(11111)

        assert "AKTIF" in gui.nudge_active_indicator.cget("text")
        assert gui.nudge_active_indicator.cget("fg") == monitor.PALETTE["success"]
        assert "Interaksi otomatis diizinkan" in gui.nudge_status_var.get()
        assert "Matikan Nudge" in gui.nudge_toggle_btn.cget("text")

        settings.enabled = False
        gui.nudge_store.set(11111, settings)
        gui._refresh_nudge_status_indicator(11111)

        assert "NONAKTIF" in gui.nudge_active_indicator.cget("text")
        assert gui.nudge_active_indicator.cget("fg") in (
            monitor.PALETTE["danger"],
            monitor.PALETTE["muted"],
        )
        assert "tidak akan memulai interaksi otomatis" in gui.nudge_status_var.get()
        assert "Nyalakan Nudge" in gui.nudge_toggle_btn.cget("text")
    finally:
        root.destroy()


def test_nudge_status_indicator_global_blokir(monkeypatch, tmp_path):
    from tools import monitor

    root = tk.Tk()
    root.withdraw()
    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    monkeypatch.setattr(monitor, "GROUP_PROACTIVE_ENABLED", False)
    gui = monitor.BotMonitorGUI(root)
    try:
        gui.nudge_channel_var.set("11111")
        settings = gui.nudge_store.get(11111)
        settings.enabled = True
        gui.nudge_store.set(11111, settings)
        gui._refresh_nudge_status_indicator(11111)

        assert "DIBLOKIR GLOBAL" in gui.nudge_active_indicator.cget("text")
    finally:
        root.destroy()


def test_nudge_status_indicator_via_handlers(monkeypatch, tmp_path):
    from tools import monitor

    root = tk.Tk()
    root.withdraw()
    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    gui = monitor.BotMonitorGUI(root)
    try:
        gui.nudge_channel_var.set("11111")

        # Load: default enabled True (GROUP_PROACTIVE_ENABLED default True) → AKTIF
        gui._load_nudge_settings()
        assert "AKTIF" in gui.nudge_active_indicator.cget("text")
        assert "Matikan Nudge" in gui.nudge_toggle_btn.cget("text")
        assert "Interaksi otomatis diizinkan" in gui.nudge_status_var.get()

        # Toggle OFF → NONAKTIF, tombol Nyalakan Nudge
        gui._toggle_nudge_enabled()
        assert "NONAKTIF" in gui.nudge_active_indicator.cget("text")
        assert "Nyalakan Nudge" in gui.nudge_toggle_btn.cget("text")
        assert "tidak akan memulai interaksi otomatis" in gui.nudge_status_var.get()

        # Toggle ON → AKTIF
        gui._toggle_nudge_enabled()
        assert "AKTIF" in gui.nudge_active_indicator.cget("text")
        assert "Matikan Nudge" in gui.nudge_toggle_btn.cget("text")

        # Load lagi setelah diubah store → sinkron
        settings = gui.nudge_store.get(11111)
        settings.enabled = False
        gui.nudge_store.set(11111, settings)
        gui._load_nudge_settings()
        assert "NONAKTIF" in gui.nudge_active_indicator.cget("text")

        # Reset ke default → kembali AKTIF
        gui._reset_nudge_settings()
        assert "AKTIF" in gui.nudge_active_indicator.cget("text")
        assert "Matikan Nudge" in gui.nudge_toggle_btn.cget("text")
    finally:
        root.destroy()


def test_save_nudge_settings_shows_error_when_store_fails(monkeypatch, tmp_path):
    from tools import monitor

    root = tk.Tk()
    root.withdraw()
    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    gui = monitor.BotMonitorGUI(root)
    try:
        gui.nudge_channel_var.set("11111")
        monkeypatch.setattr(
            "os.replace", lambda *a, **k: (_ for _ in ()).throw(OSError("denied"))
        )
        gui._save_nudge_settings()
        status = gui.nudge_status_var.get()
        assert "gagal" in status.lower(), f"expected failure status, got: {status}"
    finally:
        root.destroy()


def test_nudge_settings_persist_across_gui_restart(monkeypatch, tmp_path):
    from tools import monitor

    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    # Catu GUI pertama: simpan settings ke file disk.
    root1 = tk.Tk()
    root1.withdraw()
    gui1 = monitor.BotMonitorGUI(root1)
    gui1.nudge_channel_var.set("11111")
    gui1.nudge_talkativeness_var.set("very_talkative")
    gui1.nudge_adv_vars["idle_seconds"].set("120")
    gui1._save_nudge_settings()
    assert "tersimpan" in gui1.nudge_status_var.get()
    root1.destroy()

    # Simulasi restart: buat GUI baru dengan path file yang sama, lalu load.
    root2 = tk.Tk()
    root2.withdraw()
    gui2 = monitor.BotMonitorGUI(root2)
    gui2.nudge_channel_var.set("11111")
    gui2._load_nudge_settings()
    assert gui2.nudge_talkativeness_var.get() == "very_talkative"
    assert gui2.nudge_adv_vars["idle_seconds"].get() == "120.0"
    root2.destroy()


def _make_gui_with_tmp_settings(monkeypatch, tmp_path):
    """GUI dengan HISTORY_DIR dan runtime_settings.json keduanya di tmp_path."""
    import core.runtime_settings as rs

    monkeypatch.setattr(monitor, "HISTORY_DIR", tmp_path)
    # save/load dialog length memakai runtime_settings.SETTINGS_PATH (bukan
    # monitor.HISTORY_DIR), arahkan juga ke tmp supaya test tidak menulis ke
    # file penyimpanan riil.
    monkeypatch.setattr(rs, "SETTINGS_PATH", tmp_path / "runtime_settings.json")
    root = tk.Tk()
    root.withdraw()
    gui = monitor.BotMonitorGUI(root)
    return root, gui, rs


def test_dialogue_length_save_verifies_disk_and_reload_uses_short(monkeypatch, tmp_path):
    root, gui, rs = _make_gui_with_tmp_settings(monkeypatch, tmp_path)
    try:
        gui.dialogue_length_var.set("short")
        gui.save_roleplay_settings()
        status = gui.roleplay_status_var.get()
        # Status menyatakan tersimpan & terverifikasi di disk, dan runtime BELUM
        # diklaim sudah diterapkan (hanya "akan dipakai pada balasan berikutnya").
        assert "TERSIMPAN" in status.upper()
        assert "terverifikasi" in status.lower()
        assert "belum segera" in status.lower()
        # Nilai benar-benar ada di disk dan terbaca ulang.
        assert rs.get_dialogue_length() == "short"
        assert "PENDEK" in rs.dialogue_length_instruction()
        # Reload halaman memunculkan nilai dari disk (bukan state GUI lama).
        gui.show_roleplay_page()
        assert gui.dialogue_length_var.get() == "short"
    finally:
        root.destroy()


def test_dialogue_length_save_failure_shows_error_no_false_success(
    monkeypatch, tmp_path
):
    root, gui, rs = _make_gui_with_tmp_settings(monkeypatch, tmp_path)
    try:
        # Default medium (file belum ada) -> pastikan baseline bukan short.
        assert rs.get_dialogue_length() == "medium"
        monkeypatch.setattr(
            "os.replace",
            lambda *a, **k: (_ for _ in ()).throw(OSError("denied")),
        )
        gui.dialogue_length_var.set("short")
        gui.save_roleplay_settings()
        status = gui.roleplay_status_var.get()
        assert "gagal" in status.lower()
        # Tidak boleh ada notifikasi sukses.
        assert "TERSIMPAN" not in status.upper()
        assert rs.get_dialogue_length() == "medium"
    finally:
        root.destroy()


def test_nudge_save_verifies_disk_and_other_channel_untouched(monkeypatch, tmp_path):
    root, gui, _ = _make_gui_with_tmp_settings(monkeypatch, tmp_path)
    try:
        gui.nudge_channel_var.set("111")
        # Default enabled True -> toggle menjadi OFF.
        gui._toggle_nudge_enabled()
        assert "NONAKTIF" in gui.nudge_active_indicator.cget("text")
        save_status = gui.nudge_save_var.get().lower()
        assert "terverifikasi" in save_status
        assert "belum segera" in save_status  # runtime belum diklaim diterapkan
        # Channel lain tidak ikut berubah.
        assert gui.nudge_store.get(222).enabled is True
        # Reload dari disk: channel 111 tetap OFF, 222 tetap default ON.
        gui.nudge_store.reload()
        assert gui.nudge_store.get(111).enabled is False
        assert gui.nudge_store.get(222).enabled is True
    finally:
        root.destroy()


def test_dialogue_length_change_applies_to_next_prompt_without_restart(
    monkeypatch, tmp_path
):
    root, gui, rs = _make_gui_with_tmp_settings(monkeypatch, tmp_path)
    try:
        # Simpan Pendek -> instruksi berikutnya memakai PENDEK.
        gui.dialogue_length_var.set("short")
        gui.save_roleplay_settings()
        assert "PENDEK" in rs.dialogue_length_instruction()
        # Tanpa restart, ubah ke Panjang dan simpan -> instruksi berikutnya PANJANG.
        gui.dialogue_length_var.set("long")
        gui.save_roleplay_settings()
        assert "PANJANG" in rs.dialogue_length_instruction()
        assert rs.get_dialogue_length() == "long"
        # Reload halaman dari disk juga menunjukkan Panjang.
        gui.show_roleplay_page()
        assert gui.dialogue_length_var.get() == "long"
        assert "PANJANG" in rs.dialogue_length_instruction()
    finally:
        root.destroy()


def test_nudge_toggle_failure_shows_danger_no_false_success(monkeypatch, tmp_path):
    root, gui, _ = _make_gui_with_tmp_settings(monkeypatch, tmp_path)
    try:
        gui.nudge_channel_var.set("111")
        assert gui.nudge_store.get(111).enabled is True
        monkeypatch.setattr(gui.nudge_store, "set", lambda cid, settings: False)
        gui._toggle_nudge_enabled()
        combined = (
            gui.nudge_status_var.get() + " " + gui.nudge_save_var.get()
        ).lower()
        assert "gagal" in combined
        # Pesan sukses ("tersimpan & terverifikasi") TIDAK boleh muncul.
        assert "terverifikasi" not in combined
        # Nilai tidak berubah (tidak ada unsaved leak).
        assert gui.nudge_store.get(111).enabled is True
    finally:
        root.destroy()
