from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

MAX_VN_CHOICES = 20
MAX_VN_LABEL_CHARS = 80

VN_INSTRUCTION = (
    "Jika adegan saat ini punya beberapa kemungkinan aksi/tanggapan user, "
    "akhiri balasan dengan blok pilihan berformat:\n"
    "[Pilihan]\n"
    "1. opsi singkat\n"
    "2. opsi singkat\n"
    "3. opsi singkat\n"
    "Gunakan 2-5 opsi yang berbeda, singkat, dan relevan dengan adegan. "
    "Jangan menulis blok pilihan jika hanya ada satu kemungkinan."
)

_HEADING_RE = re.compile(
    r"^\s*(?:"
    r"\[(?:pilihan|opsi|choice|choices)[^\]]*\]"
    r"|(?:#{1,6}\s*)?(?:\*\*|__)?(?:pilihan|opsi|choice|choices)\s*:?\s*(?:\*\*|__)?\s*:?"
    r")\s*$",
    flags=re.IGNORECASE,
)

_OPTION_RE = re.compile(
    r"^\s*(?:(?P<num>\d{1,2})\s*[.)\]:-]\s*|"
    r"(?P<letter>[A-Za-z])\s*[.)\]:-]\s*|"
    r"(?P<bullet>[•\-*])\s+)(?P<text>.+?)\s*$"
)


@dataclass(frozen=True)
class VNChoice:
    """Satu pilihan visual novel yang ditampilkan sebagai tombol Discord."""

    text: str
    label: str


def _compact(text: str) -> str:
    return " ".join((text or "").split())


def _make_label(text: str) -> str:
    compact = _compact(text)
    if len(compact) <= MAX_VN_LABEL_CHARS:
        return compact
    return compact[: MAX_VN_LABEL_CHARS - 1].rstrip() + "…"


def _is_sequential(entries: list[tuple[int, str | None, str | None, str, str]], numbered: bool) -> bool:
    values: list[int] = []
    for _, num, letter, _, _ in entries:
        if numbered:
            if not num:
                return False
            values.append(int(num))
        else:
            if not letter:
                return False
            values.append(ord(letter.upper()) - ord("A") + 1)
    return all(value == index + 1 for index, value in enumerate(values))


def parse_vn_choices(
    raw_text: str, *, max_choices: int = MAX_VN_CHOICES
) -> tuple[str, list[VNChoice]]:
    """Pisahkan blok pilihan di akhir balasan menjadi tombol VN.

    Mengembalikan ``(body_bersih, daftar_pilihan)``. Bila tidak ada blok
    pilihan yang valid, teks asli dikembalikan utuh tanpa tombol.
    """
    original = raw_text or ""
    stripped = original.rstrip()
    if not stripped or max_choices <= 0:
        return original, []

    lines = stripped.splitlines()
    entries: list[tuple[int, str | None, str | None, str, str]] = []
    index = len(lines) - 1
    while index >= 0:
        line = lines[index]
        if not line.strip():
            break
        match = _OPTION_RE.match(line)
        if not match:
            break
        text = _compact(match.group("text"))
        if not text:
            break
        entries.append(
            (
                index,
                match.group("num"),
                match.group("letter"),
                match.group("bullet") or "",
                text,
            )
        )
        index -= 1
    entries.reverse()

    if len(entries) < 2:
        return original, []

    heading_index: int | None = None
    probe = entries[0][0] - 1
    while probe >= 0 and not lines[probe].strip():
        probe -= 1
    if probe >= 0 and _HEADING_RE.match(lines[probe]):
        heading_index = probe

    numbered = all(entry[1] for entry in entries)
    lettered = all(entry[2] for entry in entries)
    if heading_index is None:
        if not (
            (numbered and _is_sequential(entries, numbered=True))
            or (lettered and _is_sequential(entries, numbered=False))
        ):
            return original, []

    if len(entries) > max_choices:
        converted = entries[:max_choices]
        leftover = entries[max_choices:]
    else:
        converted = entries
        leftover = []

    body_end = heading_index if heading_index is not None else entries[0][0]
    body = "\n".join(lines[:body_end]).rstrip()
    if leftover:
        sisa_teks = "\n".join(lines[index] for index, *_ in leftover)
        body = f"{body}\n\n{sisa_teks}" if body else sisa_teks
    if not body:
        body = "*Pilih salah satu aksi di bawah.*"

    choices = [
        VNChoice(text=entry[4], label=_make_label(entry[4]))
        for entry in converted
    ]
    return body, choices


def parse_vn_choices_from_history(raw_texts: Iterable[str]) -> list[VNChoice]:
    """Helper opsional untuk mengambil pilihan dari beberapa teks berurutan."""
    for raw in reversed(list(raw_texts or [])):
        _, choices = parse_vn_choices(raw)
        if choices:
            return choices
    return []
