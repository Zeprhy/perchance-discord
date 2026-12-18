from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Optional

import discord

from ui.formatter import embed_color_for_session

BRIDGE_PREFIX_RE = re.compile(r"^\s*\[\[[^\]\n]+\]\]\s*:\s*")
PHONE_MAX_REPLY_CHARS = 1800
PHONE_MAX_USER_CHARS = 500


def clean_phone_reply(text: str) -> str:
    clean = BRIDGE_PREFIX_RE.sub("", (text or "").strip())
    clean = re.sub(r"\n{3,}", "\n\n", clean)
    return clean[:PHONE_MAX_REPLY_CHARS].strip()


def build_phone_embed(
    char_name: str,
    user_name: str,
    user_text: str,
    reply_text: str,
    *,
    color: Optional[int] = None,
    now: Optional[datetime] = None,
) -> discord.Embed:
    """Bangun kartu tampilan chat HP/SMS untuk mode ``!text``."""
    color_val = embed_color_for_session(None) if color is None else color
    timestamp = (now or datetime.now()).strftime("%H:%M")
    user_clean = " ".join((user_text or "").split())[:PHONE_MAX_USER_CHARS]
    reply_clean = clean_phone_reply(reply_text) or "*(tidak ada balasan)*"

    embed = discord.Embed(
        title=f"📱 {char_name}",
        description=(
            f"`Online` · `{timestamp}`\n"
            "────────────────────\n"
            f"**{user_name}** `{timestamp}`\n{user_clean}\n\n"
            f"**{char_name}** `{timestamp}`\n{reply_clean}"
        ),
        color=color_val,
    )
    embed.set_footer(text="Phone / SMS Mode")
    return embed
