from __future__ import annotations

import json

import core.runtime_settings as rs


def test_runtime_mode_default_dan_backward_compat(tmp_path, monkeypatch):
    path = tmp_path / "runtime_settings.json"
    path.write_text(
        json.dumps({"dialogue_length": "long", "vn_enabled": True}),
        encoding="utf-8",
    )
    monkeypatch.setattr(rs, "SETTINGS_PATH", path)
    assert rs.get_runtime_mode() == "native"
    assert rs.get_dialogue_length() == "long"
    assert rs.is_vn_enabled() is True

    assert rs.set_runtime_mode("docker") == "docker"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["runtime_mode"] == "docker"
    assert data["dialogue_length"] == "long"
    assert data["vn_enabled"] is True
    assert rs.get_runtime_mode() == "docker"


def test_runtime_mode_validasi_nilai(tmp_path, monkeypatch):
    path = tmp_path / "runtime_settings.json"
    monkeypatch.setattr(rs, "SETTINGS_PATH", path)
    assert rs.normalize_runtime_mode(" Native ") == "native"
    assert rs.normalize_runtime_mode("DOCKER") == "docker"
    assert rs.normalize_runtime_mode("invalid") == "native"
    assert rs.normalize_runtime_mode(None) == "native"
    assert rs.set_runtime_mode("invalid") == "native"
    assert rs.get_runtime_mode() == "native"


def test_runtime_mode_toleran_file_rusak(tmp_path, monkeypatch):
    path = tmp_path / "runtime_settings.json"
    path.write_text("{rusak", encoding="utf-8")
    monkeypatch.setattr(rs, "SETTINGS_PATH", path)
    assert rs.get_runtime_mode() == "native"
    path.write_text(json.dumps(["bukan", "dict"]), encoding="utf-8")
    assert rs.get_runtime_mode() == "native"
