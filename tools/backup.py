"""Backup arsip zip untuk data runtime bot (history, characters, behaviour, bridge/data).

SQLite dibackup lewat ``sqlite3.Connection.backup()`` agar konsisten meskipun
database sedang memakai WAL dan mungkin ditulis proses bridge.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence

DEFAULT_SOURCES: tuple[str, ...] = (
    "history",
    "characters",
    "behaviour",
    "bridge/data",
)
SQLITE_SUFFIXES = {".db", ".sqlite", ".sqlite3"}
SQLITE_SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")
MANIFEST_NAME = "manifest.json"
ARCHIVE_GLOB = "backup-*.zip"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _is_sqlite_sidecar(path: Path) -> bool:
    name = path.name.lower()
    return any(name.endswith(suffix) for suffix in SQLITE_SIDECAR_SUFFIXES)


def _iter_source_files(
    base_dir: Path,
    sources: Sequence[str],
    include_env: bool,
) -> Iterable[tuple[Path, str]]:
    seen: set[str] = set()
    candidates = list(sources)
    if include_env:
        candidates.append(".env")
    for source in candidates:
        source_path = base_dir / source
        if not source_path.exists():
            continue
        if source_path.is_file():
            files = [source_path]
        else:
            files = sorted(
                p for p in source_path.rglob("*") if p.is_file()
            )
        for path in files:
            if path.is_symlink() or _is_sqlite_sidecar(path):
                continue
            arcname = path.relative_to(base_dir).as_posix()
            if arcname in seen:
                continue
            seen.add(arcname)
            yield path, arcname


def _read_file_bytes(path: Path, temp_dir: Path) -> bytes:
    if path.suffix.lower() in SQLITE_SUFFIXES:
        snapshot = temp_dir / f"{uuid.uuid4().hex}{path.suffix}"
        try:
            src = sqlite3.connect(str(path))
            try:
                dst = sqlite3.connect(str(snapshot))
                try:
                    src.backup(dst)
                finally:
                    dst.close()
            finally:
                src.close()
            return snapshot.read_bytes()
        finally:
            try:
                snapshot.unlink()
            except OSError:
                pass
    return path.read_bytes()


def verify_backup(zip_path: Path) -> bool:
    """Verifikasi manifest dan checksum semua file di arsip backup."""
    try:
        with zipfile.ZipFile(zip_path) as zf:
            raw_manifest = zf.read(MANIFEST_NAME)
            manifest = json.loads(raw_manifest.decode("utf-8"))
            if not isinstance(manifest, dict) or manifest.get("version") != 1:
                return False
            files = manifest.get("files")
            if not isinstance(files, dict) or not files:
                return False
            names = set(zf.namelist())
            if MANIFEST_NAME not in names:
                return False
            for arcname, expected_hash in files.items():
                if not isinstance(arcname, str) or not isinstance(expected_hash, str):
                    return False
                if arcname not in names:
                    return False
                actual_hash = _sha256(zf.read(arcname))
                if actual_hash != expected_hash:
                    return False
            extra = names - set(files) - {MANIFEST_NAME}
            if extra:
                return False
            return True
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return False


def _apply_retention(output_dir: Path, retention: int) -> None:
    keep = max(0, int(retention))
    archives = sorted(output_dir.glob(ARCHIVE_GLOB))
    for old in archives[: max(0, len(archives) - keep)]:
        try:
            old.unlink()
        except OSError:
            pass


def create_backup(
    output_dir: Path,
    *,
    base_dir: Path | None = None,
    sources: Sequence[str] | None = None,
    include_env: bool = False,
    retention: int | None = None,
    dry_run: bool = False,
) -> Path | None:
    """Buat arsip backup zip; kembalikan path arsip atau ``None`` saat dry-run."""
    base = Path(base_dir) if base_dir is not None else _repo_root()
    out = Path(output_dir)
    selected_sources = tuple(DEFAULT_SOURCES if sources is None else sources)
    entries = list(_iter_source_files(base, selected_sources, include_env))
    if not entries:
        raise ValueError("Tidak ada file sumber untuk dibackup.")
    if dry_run:
        return None

    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    archive_path = out / f"backup-{stamp}-{uuid.uuid4().hex[:6]}.zip"

    files_manifest: dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="rp-backup-") as tmp:
        temp_dir = Path(tmp)
        partial = temp_dir / archive_path.name
        with zipfile.ZipFile(
            partial, "w", compression=zipfile.ZIP_DEFLATED
        ) as zf:
            for path, arcname in entries:
                data = _read_file_bytes(path, temp_dir)
                files_manifest[arcname] = _sha256(data)
                zf.writestr(arcname, data)
            manifest = {
                "version": 1,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "files": files_manifest,
            }
            zf.writestr(
                MANIFEST_NAME,
                json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8"),
            )
        shutil.move(str(partial), str(archive_path))

    if retention is not None:
        _apply_retention(out, retention)
    return archive_path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backup data runtime bot RP.")
    parser.add_argument(
        "--output-dir",
        default="backups",
        help="Direktori tujuan arsip backup (default: backups)",
    )
    parser.add_argument(
        "--base-dir",
        default=None,
        help="Root proyek yang dibackup (default: root repo)",
    )
    parser.add_argument(
        "--include-env",
        action="store_true",
        help="Ikut sertakan file .env (berisi rahasia!)",
    )
    parser.add_argument(
        "--retention",
        type=int,
        default=None,
        help="Simpan hanya N arsip backup terbaru",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Tampilkan rencana tanpa menulis arsip",
    )
    args = parser.parse_args(argv)
    try:
        archive = create_backup(
            Path(args.output_dir),
            base_dir=Path(args.base_dir) if args.base_dir else None,
            include_env=args.include_env,
            retention=args.retention,
            dry_run=args.dry_run,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if archive is None:
        print("Dry-run: tidak ada arsip yang dibuat.")
    else:
        print(f"Backup dibuat: {archive}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
