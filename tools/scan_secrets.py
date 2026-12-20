"""Pemindai secret sederhana untuk repositori (tanpa dependency eksternal).

Pemakaian:
    python -m tools.scan_secrets [PATH ...]

Exit code 0 bila bersih, 1 bila ada temuan.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any, Iterable

SECRET_PATTERNS: dict[str, re.Pattern[str]] = {
    "discord_token": re.compile(r"[MN][A-Za-z\d]{23}\.[\w-]{6}\.[\w-]{27}"),
    "bearer_token": re.compile(
        r"Bearer\s+[A-Za-z0-9._~+/-]{20,}=*", re.IGNORECASE
    ),
}

SKIP_DIRS = {
    ".git",
    ".superpowers",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "bridge",
    "logs",
    "history",
    "characters",
    "backups",
}

SKIP_BASENAMES = {".env.example"}


def _is_skipped_env_file(path: Path) -> bool:
    name = path.name
    if name in SKIP_BASENAMES:
        return False
    return name == ".env" or name.startswith(".env.")


def scan_text(text: str) -> list[tuple[int, str]]:
    """Kembalikan daftar (nomor_baris, nama_rule) untuk setiap temuan."""
    findings: list[tuple[int, str]] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for rule, pattern in SECRET_PATTERNS.items():
            if pattern.search(line):
                findings.append((lineno, rule))
    return findings


def _iter_files(paths: Iterable[Path]) -> Iterable[Path]:
    for path in paths:
        if path.is_file():
            yield path
            continue
        if not path.is_dir():
            continue
        for candidate in sorted(path.rglob("*")):
            if not candidate.is_file():
                continue
            rel_parts = candidate.relative_to(path).parts[:-1]
            if any(part in SKIP_DIRS for part in rel_parts):
                continue
            if any(part in SKIP_DIRS for part in candidate.parts):
                continue
            yield candidate


def scan_paths(paths: Iterable[Path]) -> list[dict[str, Any]]:
    """Pindai file/direktori dan kembalikan temuan sebagai dict."""
    results: list[dict[str, Any]] = []
    seen: set[Path] = set()
    for file_path in _iter_files(paths):
        resolved = file_path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if file_path.name in SKIP_BASENAMES or _is_skipped_env_file(file_path):
            continue
        try:
            text = file_path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for lineno, rule in scan_text(text):
            results.append({"path": str(file_path), "line": lineno, "rule": rule})
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pindai secret di repositori.")
    parser.add_argument("paths", nargs="*", default=["."], help="File atau direktori")
    args = parser.parse_args(argv)
    targets = [Path(p) for p in (args.paths or ["."])]
    findings = scan_paths(targets)
    for finding in findings:
        print(f"{finding['path']}:{finding['line']} {finding['rule']}")
    if findings:
        print(f"Ditemukan {len(findings)} potensi secret.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
