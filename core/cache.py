from __future__ import annotations

from pathlib import Path


def file_signature(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


class FileCache:
    """Cache isi file berbasis mtime + ukuran agar tidak membaca disk berulang kali."""

    def __init__(self) -> None:
        self._entries: dict[Path, tuple[tuple[int, int], str]] = {}

    def read_text(self, path: Path) -> str:
        signature = file_signature(path)
        if signature is None:
            self._entries.pop(path, None)
            return ""

        cached = self._entries.get(path)
        if cached is not None and cached[0] == signature:
            return cached[1]

        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            self._entries.pop(path, None)
            return ""

        self._entries[path] = (signature, text)
        return text

    def clear(self) -> None:
        self._entries.clear()
