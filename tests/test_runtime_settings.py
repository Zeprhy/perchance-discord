from __future__ import annotations

import json
import threading
import time

import pytest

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


def test_update_settings_dua_thread_tidak_kehilangan_key(tmp_path, monkeypatch):
    path = tmp_path / "runtime_settings.json"
    monkeypatch.setattr(rs, "SETTINGS_PATH", path)
    original_read = rs._read_settings

    def slow_read(*, strict=False):
        data = original_read(strict=strict)
        if strict:
            time.sleep(0.05)
        return data

    monkeypatch.setattr(rs, "_read_settings", slow_read)
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def writer(fn):
        try:
            barrier.wait(timeout=2)
            fn()
        except BaseException as exc:  # pragma: no cover - assertion below
            errors.append(exc)

    t1 = threading.Thread(target=writer, args=(lambda: rs.set_runtime_mode("docker"),))
    t2 = threading.Thread(target=writer, args=(lambda: rs.set_dialogue_length("long"),))
    t1.start()
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)
    assert not errors
    assert not t1.is_alive() and not t2.is_alive()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["runtime_mode"] == "docker"
    assert data["dialogue_length"] == "long"
    assert rs.get_runtime_mode() == "docker"
    assert rs.get_dialogue_length() == "long"


def test_setter_melempar_error_jika_write_gagal(tmp_path, monkeypatch):
    path = tmp_path / "runtime_settings.json"
    monkeypatch.setattr(rs, "SETTINGS_PATH", path)
    rs.set_runtime_mode("native")
    original_replace = rs.os.replace

    def failing_replace(src, dst):
        raise OSError("disk penuh")

    monkeypatch.setattr(rs.os, "replace", failing_replace)
    with pytest.raises(rs.SettingsWriteError):
        rs.set_runtime_mode("docker")
    monkeypatch.setattr(rs.os, "replace", original_replace)
    assert rs.get_runtime_mode() == "native"
    assert not list(tmp_path.glob("*.tmp"))


def test_setter_tidak_menimpa_saat_read_error(tmp_path, monkeypatch):
    path = tmp_path / "runtime_settings.json"
    monkeypatch.setattr(rs, "SETTINGS_PATH", path)
    path.write_text(json.dumps({"runtime_mode": "native", "vn_enabled": True}), encoding="utf-8")
    original_read_text = rs.Path.read_text

    def failing_read_text(self, *args, **kwargs):
        if self == path:
            raise PermissionError("akses ditolak")
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(rs.Path, "read_text", failing_read_text)
    with pytest.raises(rs.SettingsReadError):
        rs.set_dialogue_length("long")
    monkeypatch.setattr(rs.Path, "read_text", original_read_text)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data == {"runtime_mode": "native", "vn_enabled": True}


def test_corrupt_json_dibackup_dan_default(tmp_path, monkeypatch):
    path = tmp_path / "runtime_settings.json"
    path.write_text("{rusak", encoding="utf-8")
    monkeypatch.setattr(rs, "SETTINGS_PATH", path)
    assert rs.get_runtime_mode() == "native"
    backups = list(tmp_path.glob("runtime_settings.json.corrupt.*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{rusak"
    assert not path.exists()
    assert rs.get_runtime_mode() == "native"
    assert len(list(tmp_path.glob("runtime_settings.json.corrupt.*"))) == 1


def test_temp_file_unik_dan_tidak_tertinggal(tmp_path, monkeypatch):
    path = tmp_path / "runtime_settings.json"
    monkeypatch.setattr(rs, "SETTINGS_PATH", path)
    original_replace = rs.os.replace
    sources: list[str] = []

    def recording_replace(src, dst):
        sources.append(str(src))
        original_replace(src, dst)

    monkeypatch.setattr(rs.os, "replace", recording_replace)
    rs.set_runtime_mode("native")
    rs.set_runtime_mode("docker")
    assert len(sources) == 2
    assert len(set(sources)) == 2
    assert all(not name.endswith("runtime_settings.json.tmp") for name in sources)
    assert not list(tmp_path.glob("*.tmp"))
