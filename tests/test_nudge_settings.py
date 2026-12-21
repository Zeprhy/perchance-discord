from core.nudge_settings import NudgeSettings, NudgeSettingsStore


def test_default_settings_from_env_when_no_override():
    store = NudgeSettingsStore(state_path=None)
    s = store.get(12345)
    assert s.enabled is True  # GROUP_PROACTIVE_ENABLED default true
    assert s.talkativeness == "balanced"
    assert s.scene_event_frequency == "occasional"


def test_set_and_get_roundtrip():
    store = NudgeSettingsStore(state_path=None)
    s = NudgeSettings(enabled=False, talkativeness="silent")
    store.set(12345, s)
    got = store.get(12345)
    assert got.enabled is False
    assert got.talkativeness == "silent"


def test_reset_removes_override():
    store = NudgeSettingsStore(state_path=None)
    store.set(12345, NudgeSettings(enabled=False))
    store.reset(12345)
    got = store.get(12345)
    assert got.enabled is True  # back to default


def test_effective_enabled_respects_global_env_false():
    store = NudgeSettingsStore(state_path=None)
    store.set(12345, NudgeSettings(enabled=True))
    # Simulasi: global env false -> effective enabled harus False
    assert store.effective_enabled(12345, global_proactive_enabled=False) is False


def test_initiative_probability_by_talkativeness():
    store = NudgeSettingsStore(state_path=None)
    assert store.initiative_probability(1, talkativeness="silent") == 0.05
    assert store.initiative_probability(1, talkativeness="shy") == 0.25
    assert store.initiative_probability(1, talkativeness="balanced") == 0.50
    assert store.initiative_probability(1, talkativeness="talkative") == 0.75
    assert store.initiative_probability(1, talkativeness="very_talkative") == 0.95
    assert store.initiative_probability(1, talkativeness="custom", value=30) == 0.30


def test_scene_event_chance_by_frequency():
    store = NudgeSettingsStore(state_path=None)
    assert store.scene_event_chance(1, frequency="rare") == 0.10
    assert store.scene_event_chance(1, frequency="occasional") == 0.35
    assert store.scene_event_chance(1, frequency="frequent") == 0.60
    assert store.scene_event_chance(1, frequency="very_frequent") == 0.85


def test_persist_and_reload_simulates_restart():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "nudge_settings.json"
        store = NudgeSettingsStore(state_path=path)
        store.set(12345, NudgeSettings(enabled=False, talkativeness="very_talkative"))
        # Simulasi restart: buat store baru dengan path yang sama
        store2 = NudgeSettingsStore(state_path=path)
        got = store2.get(12345)
        assert got.enabled is False
        assert got.talkativeness == "very_talkative"


def test_corrupt_json_falls_back_to_default():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "nudge_settings.json"
        path.write_text("not valid json {{{")
        store = NudgeSettingsStore(state_path=path)
        got = store.get(12345)
        assert got.enabled is True  # default
        assert got.talkativeness == "balanced"


def test_nudge_store_set_returns_save_status(monkeypatch, tmp_path):
    from core.nudge_settings import NudgeSettings, NudgeSettingsStore

    path = tmp_path / "nudge_settings.json"
    store = NudgeSettingsStore(state_path=path)
    monkeypatch.setattr(
        "os.replace", lambda *a, **k: (_ for _ in ()).throw(OSError("denied"))
    )
    result = store.set(12345, NudgeSettings(enabled=False))
    assert result is False


def test_nudge_store_reset_returns_save_status(monkeypatch, tmp_path):
    from core.nudge_settings import NudgeSettings, NudgeSettingsStore

    path = tmp_path / "nudge_settings.json"
    store = NudgeSettingsStore(state_path=path)
    store.set(12345, NudgeSettings(enabled=False))
    monkeypatch.setattr(
        "os.replace", lambda *a, **k: (_ for _ in ()).throw(OSError("denied"))
    )
    result = store.reset(12345)
    assert result is False


def test_store_picks_up_other_process_write_without_restart(tmp_path):
    """Tulis dari proses lain (GUI) harus terlihat oleh store yang sama tanpa restart."""
    path = tmp_path / "nudge_settings.json"
    gui_store = NudgeSettingsStore(state_path=path)
    bot_store = NudgeSettingsStore(state_path=path)

    assert bot_store.get(42).enabled is True  # default

    gui_store.set(42, NudgeSettings(enabled=False))

    # Bot (store instance berbeda) membaca ulang dari disk otomatis.
    assert bot_store.get(42).enabled is False
    # Channel lain tidak ikut berubah.
    assert bot_store.get(43).enabled is True


def test_failed_set_does_not_leak_unsaved_value(tmp_path, monkeypatch):
    path = tmp_path / "nudge_settings.json"
    store = NudgeSettingsStore(state_path=path)
    monkeypatch.setattr(
        "os.replace", lambda *a, **k: (_ for _ in ()).throw(OSError("denied"))
    )
    result = store.set(77, NudgeSettings(enabled=False))
    assert result is False
    # Nilai yang belum tersimpan tidak boleh muncul dari get().
    assert store.get(77).enabled is True


def test_coordinator_applies_nudge_off_without_restart(tmp_path):
    from core.group import RPGroupCoordinator

    path = tmp_path / "nudge_settings.json"
    gui_store = NudgeSettingsStore(state_path=path)
    coord = RPGroupCoordinator(
        enabled=True, nudge_store=NudgeSettingsStore(state_path=path)
    )

    assert coord._channel_proactive_enabled(42) is True

    # Proses GUI menulis OFF untuk channel 42 (file disk).
    gui_store.set(42, NudgeSettings(enabled=False))

    # Coordinator yang sama (tanpa restart) harus langsung hormati OFF.
    assert coord._channel_proactive_enabled(42) is False
    coord.apply_nudge_settings(42)
    assert coord.proactive_enabled is False
