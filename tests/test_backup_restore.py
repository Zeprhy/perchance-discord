import json
import sqlite3
import zipfile

import pytest

from tools.backup import create_backup, main as backup_main, verify_backup
from tools.restore import restore_backup


def _make_fixture(root):
    (root / "history").mkdir(parents=True)
    (root / "history" / "seika_state.json").write_text(
        '{"chat_id":"c1"}', encoding="utf-8"
    )
    db = root / "bridge" / "data" / "chat.db"
    db.parent.mkdir(parents=True)
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE t(x)")
    conn.execute("INSERT INTO t VALUES (42)")
    conn.commit()
    conn.close()


def test_backup_restore_roundtrip(tmp_path):
    src = tmp_path / "src"
    _make_fixture(src)
    archive = create_backup(tmp_path / "backups", base_dir=src)
    assert archive.exists() and verify_backup(archive) is True
    dst = tmp_path / "dst"
    dst.mkdir()
    restore_backup(archive, dst, force=True)
    assert json.loads((dst / "history" / "seika_state.json").read_text()) == {
        "chat_id": "c1"
    }
    conn = sqlite3.connect(dst / "bridge" / "data" / "chat.db")
    assert conn.execute("SELECT x FROM t").fetchone() == (42,)
    conn.close()


def test_checksum_korup_terdeteksi(tmp_path):
    src = tmp_path / "src"
    _make_fixture(src)
    archive = create_backup(tmp_path / "b", base_dir=src)
    broken = tmp_path / "broken.zip"
    with zipfile.ZipFile(archive) as zin, zipfile.ZipFile(broken, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename.endswith("seika_state.json"):
                data = b"tampered"
            zout.writestr(item, data)
    assert verify_backup(broken) is False
    with pytest.raises(ValueError):
        restore_backup(broken, tmp_path / "dst", force=True)


def test_dry_run_dan_retention(tmp_path):
    src = tmp_path / "src"
    _make_fixture(src)
    out = tmp_path / "b"
    assert create_backup(out, base_dir=src, dry_run=True) is None
    assert not out.exists()
    for _ in range(3):
        create_backup(out, base_dir=src)
    create_backup(out, base_dir=src, retention=2)
    assert len(list(out.glob("backup-*.zip"))) == 2


def test_backup_kosong_ditolak(tmp_path):
    src = tmp_path / "empty"
    src.mkdir()
    out = tmp_path / "backups"
    with pytest.raises(ValueError):
        create_backup(out, base_dir=src)
    assert not list(tmp_path.rglob("backup-*.zip"))
    assert backup_main(["--base-dir", str(src), "--output-dir", str(out)]) == 1
    assert not list(tmp_path.rglob("backup-*.zip"))
