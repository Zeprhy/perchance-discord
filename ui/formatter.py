from __future__ import annotations

import re
from typing import Any

import discord

from core.cache import FileCache
from core.config import STYLE_PATH

DIALOG_RE = re.compile(r'(?:\*\*)?[“"]([^"\n”]+)[”"](?:\*\*)?')
_style_cache = FileCache()

# Warna default embed per mood (bisa di-override lewat ui/style.txt: mood_<nama> = hex).
MOOD_COLORS: dict[str, str] = {
    "senang": "f1c40f",
    "salting": "eb459e",
    "kesal": "e74c3c",
    "sedih": "5865f2",
    "ngantuk": "9b59b6",
    "serius": "1abc9c",
}


def load_style_config() -> dict[str, str]:
    cfg = {"mode": "blockquote", "embed_color": "2b2d31"}
    raw = _style_cache.read_text(STYLE_PATH)
    if not raw:
        return cfg

    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, val = stripped.split("=", 1)
        cfg[key.strip().lower()] = val.strip().lower()
    return cfg


def _parse_hex_color(value: Any, default: int) -> int:
    if not value:
        return default
    try:
        return int(str(value).strip().lstrip("#"), 16)
    except ValueError:
        return default


def get_embed_color(mood: str | None = None) -> int:
    cfg = load_style_config()
    base = _parse_hex_color(cfg.get("embed_color", "2b2d31"), 0x2B2D31)
    if not mood:
        return base
    key = str(mood).strip().lower()
    if key in {"", "netral"}:
        return base
    dynamic = cfg.get("dynamic_mood_color", "true").strip().lower()
    if dynamic in {"0", "false", "no", "off"}:
        return base
    raw = cfg.get(f"mood_{key}") or MOOD_COLORS.get(key)
    return _parse_hex_color(raw, base)


def embed_color_for_session(session: Any) -> int:
    """Ambil warna embed sesuai mood karakter (fallback ke warna style.txt)."""
    mood: Any = getattr(session, "mood", None) if session is not None else None
    if not isinstance(mood, str):
        state = getattr(session, "state", None)
        if isinstance(state, dict):
            mood = state.get("mood")
    return get_embed_color(mood if isinstance(mood, str) else None)


def parse_rp_segments(raw_text: str) -> list[tuple[str, str]]:
    """Pecah balasan menjadi list [('action'|'dialog', teks)]."""
    text = raw_text.strip()
    if not text:
        return []

    segments: list[tuple[str, str]] = []
    pos = 0

    for match in DIALOG_RE.finditer(text):
        before = text[pos : match.start()].strip()
        if before:
            for line in before.splitlines():
                clean_act = line.strip().strip("*").strip()
                if clean_act:
                    segments.append(("action", clean_act))

        dialog_text = match.group(1).strip()
        if dialog_text:
            segments.append(("dialog", dialog_text))

        pos = match.end()

    tail = text[pos:].strip()
    if tail:
        for line in tail.splitlines():
            clean_act = line.strip().strip("*").strip()
            if clean_act:
                segments.append(("action", clean_act))

    return segments


def _chunk_lines(lines: list[str], max_len: int) -> list[str]:
    chunks: list[str] = []
    current = ""
    for line in lines:
        add = f"{line}\n"
        if len(current) + len(add) > max_len:
            if current.strip():
                chunks.append(current.strip())
            if len(line) > max_len:
                for i in range(0, len(line), max_len):
                    chunks.append(line[i : i + max_len])
                current = ""
            else:
                current = add
        else:
            current += add
    if current.strip():
        chunks.append(current.strip())
    return chunks or [""]


def format_rp_lines(raw_text: str, mode: str) -> list[str]:
    segments = parse_rp_segments(raw_text)
    if not segments:
        return [raw_text.strip()]

    lines: list[str] = []
    for kind, content in segments:
        if mode == "ansi":
            if kind == "action":
                lines.append(f"\u001b[0;30m*{content}*\u001b[0m")
            else:
                lines.append(f'\u001b[1;37m"{content}"\u001b[0m')
        elif mode == "plain":
            if kind == "action":
                lines.append(f"*{content}*")
            else:
                lines.append(f'**"{content}"**')
        else:
            if kind == "action":
                lines.append(f"> *{content}*")
            else:
                lines.append(f'**"{content}"**')

    return lines


def build_formatted_payloads(
    raw_text: str, *, embed_color: int | None = None
) -> list[dict[str, Any]]:
    """Bangun payload reply/edit sesuai style.txt (content atau embed)."""
    cfg = load_style_config()
    mode = cfg.get("mode", "blockquote")
    payloads: list[dict[str, Any]] = []

    if re.match(r"^\(?\[?OOC\b", raw_text.strip(), flags=re.IGNORECASE):
        for chunk in _chunk_lines(raw_text.strip().splitlines(), 1950):
            payloads.append({"content": chunk})
        return payloads

    lines = format_rp_lines(raw_text, mode)

    if mode == "embed":
        color_val = get_embed_color() if embed_color is None else embed_color
        for chunk in _chunk_lines(lines, 3900):
            payloads.append({"embed": discord.Embed(description=chunk, color=color_val)})
        return payloads

    if mode == "ansi":
        for chunk in _chunk_lines(lines, 1900):
            payloads.append({"content": f"```ansi\n{chunk}\n```"})
        return payloads

    for chunk in _chunk_lines(lines, 1950):
        payloads.append({"content": chunk})
    return payloads


async def send_formatted_reply(
    message: discord.Message,
    raw_text: str,
    *,
    view=None,
    embed_color: int | None = None,
):
    """Kirim balasan terformat; ``view`` opsional ditempel di chunk terakhir."""
    payloads = build_formatted_payloads(raw_text, embed_color=embed_color)
    sent = None
    for index, payload in enumerate(payloads):
        kwargs = {}
        if view is not None and index == len(payloads) - 1:
            kwargs["view"] = view
        if "embed" in payload:
            sent = await message.reply(embed=payload["embed"], **kwargs)
        else:
            sent = await message.reply(payload["content"], **kwargs)
    return sent


async def edit_formatted_message(
    target: discord.Message, raw_text: str, *, embed_color: int | None = None
) -> bool:
    """Edit satu pesan Discord dengan hasil format; False jika butuh >1 chunk."""
    payloads = build_formatted_payloads(raw_text, embed_color=embed_color)
    if len(payloads) != 1:
        return False
    payload = payloads[0]
    if "embed" in payload:
        await target.edit(content=None, embed=payload["embed"])
    else:
        await target.edit(content=payload["content"], embed=None)
    return True
