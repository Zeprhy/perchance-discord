from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

import discord

from ui.formatter import embed_color_for_session

BRIDGE_PREFIX_RE = re.compile(r"^\s*\[\[[^\]\n]+\]\]\s*:\s*")
PHONE_MAX_REPLY_CHARS = 1800
PHONE_MAX_USER_CHARS = 500
PHONE_DIVIDER = "─" * 18
PHONE_EMPTY_REPLY = "*(tidak ada balasan)*"


def _truncate(text: str, limit: int) -> str:
    """Potong teks aman tanpa memecah karakter Unicode/emoji."""
    value = (text or "").strip()
    if len(value) <= limit:
        return value
    if limit <= 1:
        return value[:limit]
    return value[: limit - 1].rstrip() + "…"


def clean_phone_reply(text: str) -> str:
    clean = BRIDGE_PREFIX_RE.sub("", (text or "").strip())
    clean = clean.replace("\r\n", "\n").replace("\r", "\n")
    clean = re.sub(r"\n{3,}", "\n\n", clean)
    return _truncate(clean, PHONE_MAX_REPLY_CHARS)


def clean_phone_user_text(text: str) -> str:
    clean = " ".join((text or "").replace("\r", " ").replace("\n", " ").split())
    return _truncate(clean, PHONE_MAX_USER_CHARS)


def build_phone_embed(
    char_name: str,
    user_name: str,
    user_text: str,
    reply_text: str,
    *,
    color: Optional[int] = None,
    now: Optional[datetime] = None,
    avatar_url: Optional[str] = None,
) -> discord.Embed:
    """Bangun kartu tampilan chat HP/SMS untuk mode ``!text``."""
    color_val = embed_color_for_session(None) if color is None else color
    timestamp = (now or datetime.now()).strftime("%H:%M")
    user_clean = clean_phone_user_text(user_text) or "*(pesan kosong)*"
    reply_clean = clean_phone_reply(reply_text) or PHONE_EMPTY_REPLY

    embed = discord.Embed(
        title=f"📱 {char_name}",
        description=(
            f"`🟢 Online` · `🕒 {timestamp}`\n"
            f"{PHONE_DIVIDER}\n"
            f"**{user_name}** · `{timestamp}`\n"
            f"💬 {user_clean}\n\n"
            f"**{char_name}** · `{timestamp}`\n"
            f"{reply_clean}"
        ),
        color=color_val,
    )
    if avatar_url:
        try:
            embed.set_thumbnail(url=avatar_url)
        except Exception:
            pass
    embed.set_footer(text="Phone / SMS Mode")
    return embed
