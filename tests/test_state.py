from core.state import DEFAULT_STATE, StateStore, _default_state


def test_default_state_is_independent():
    a = _default_state()
    b = _default_state()
    a["synced_lore_sigs"].append("x")
    assert b["synced_lore_sigs"] == []
    assert DEFAULT_STATE["synced_lore_sigs"] == []


def test_state_roundtrip_atomic(tmp_path):
    path = tmp_path / "state.json"
    store = StateStore(path)
    assert store.load() == {"synced_lore_sigs": [], "settings_version": 0}

    state = {
        "remote_char_id": "char_1",
        "chat_id": "chat_1",
        "persona_sig": "Ayu::pria",
        "synced_lore_sigs": ["a"],
        "settings_version": 1,
    }
    store.save(state)
    assert not (tmp_path / "state.json.tmp").exists()
    loaded = store.load()
    assert loaded == state
    assert loaded is not state


def test_state_corrupt_file_is_backed_up_and_reset(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{bukan json", encoding="utf-8")
    store = StateStore(path)

    loaded = store.load()
    assert loaded == {"synced_lore_sigs": [], "settings_version": 0}
    assert not path.exists()
    backups = list(tmp_path.glob("state.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{bukan json"


def test_state_store_save_returns_true_on_success(tmp_path):
    from core.state import StateStore

    path = tmp_path / "state.json"
    store = StateStore(path)
    result = store.save({"channels": {}})
    assert result is True


def test_state_store_save_returns_false_on_write_failure(tmp_path, monkeypatch):
    from core.state import StateStore

    path = tmp_path / "state.json"
    store = StateStore(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(
        "os.replace", lambda *a, **k: (_ for _ in ()).throw(OSError("denied"))
    )
    result = store.save({"channels": {}})
    assert result is False
