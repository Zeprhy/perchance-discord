"""Restore arsip backup buatan ``tools.backup`` secara aman (verifikasi + rollback)."""
from __future__ import annotations

import argparse
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Sequence

from tools.backup import MANIFEST_NAME, verify_backup


def _safe_extract(zip_path: Path, destination: Path) -> None:
    dest_root = destination.resolve()
    with zipfile.ZipFile(zip_path) as zf:
        for member in zf.infolist():
            if member.filename == MANIFEST_NAME:
                continue
            target = (destination / member.filename).resolve()
            if target != dest_root and dest_root not in target.parents:
                raise ValueError(f"Path tidak aman di arsip: {member.filename}")
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)


def restore_backup(
    zip_path: Path,
    target_dir: Path,
    *,
    force: bool = False,
) -> None:
    """Verifikasi arsip lalu restore isinya ke ``target_dir`` dengan rollback."""
    archive = Path(zip_path)
    target = Path(target_dir)
    if not verify_backup(archive):
        raise ValueError(f"Backup tidak valid atau checksum rusak: {archive}")
    if target.exists() and any(target.iterdir()) and not force:
        raise FileExistsError(
            f"Direktori target tidak kosong: {target}. Gunakan force=True."
        )

    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="rp-restore-") as tmp:
        tmp_path = Path(tmp)
        extract_dir = tmp_path / "extract"
        extract_dir.mkdir()
        _safe_extract(archive, extract_dir)

        rollback_dir = tmp_path / "rollback"
        rollback_dir.mkdir()
        moved_out: list[tuple[Path, Path]] = []
        moved_in: list[Path] = []
        try:
            for item in sorted(extract_dir.iterdir()):
                dest = target / item.name
                if dest.exists():
                    saved = rollback_dir / item.name
                    shutil.move(str(dest), str(saved))
                    moved_out.append((saved, dest))
                shutil.move(str(item), str(dest))
                moved_in.append(dest)
        except BaseException:
            for dest in reversed(moved_in):
                try:
                    if dest.is_dir():
                        shutil.rmtree(dest)
                    elif dest.exists():
                        dest.unlink()
                except OSError:
                    pass
            for saved, dest in reversed(moved_out):
                try:
                    shutil.move(str(saved), str(dest))
                except OSError:
                    pass
            raise


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Restore backup data runtime bot RP.")
    parser.add_argument("zip_path", help="Path arsip backup-*.zip")
    parser.add_argument("target_dir", help="Direktori target restore")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Izinkan menimpa direktori target yang tidak kosong",
    )
    args = parser.parse_args(argv)
    try:
        restore_backup(
            Path(args.zip_path), Path(args.target_dir), force=args.force
        )
    except Exception as exc:
        print(f"Restore gagal: {exc}")
        return 1
    print(f"Restore selesai: {args.target_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
