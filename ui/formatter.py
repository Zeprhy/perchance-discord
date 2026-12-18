from __future__ import annotations

import re
from typing import Any

import discord

from core.cache import FileCache
from core.config import STYLE_PATH

DIALOG_RE = re.compile(r'(?:\*\*)?[“"]([^"\n”]+)[”"](?:\*\*)?')
_style_cache = FileCache()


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


def get_embed_color() -> int:
    cfg = load_style_config()
    try:
        return int(cfg.get("embed_color", "2b2d31").lstrip("#"), 16)
    except ValueError:
        return 0x2B2D31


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


def build_formatted_payloads(raw_text: str) -> list[dict[str, Any]]:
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
        color_val = get_embed_color()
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


async def send_formatted_reply(message: discord.Message, raw_text: str, *, view=None):
    """Kirim balasan terformat; ``view`` opsional ditempel di chunk terakhir."""
    payloads = build_formatted_payloads(raw_text)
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


async def edit_formatted_message(target: discord.Message, raw_text: str) -> bool:
    """Edit satu pesan Discord dengan hasil format; False jika butuh >1 chunk."""
    payloads = build_formatted_payloads(raw_text)
    if len(payloads) != 1:
        return False
    payload = payloads[0]
    if "embed" in payload:
        await target.edit(content=None, embed=payload["embed"])
    else:
        await target.edit(content=payload["content"], embed=None)
    return True
