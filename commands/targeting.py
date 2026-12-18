from __future__ import annotations

import re
from typing import Optional

import discord

TARGET_MENTION_RE = re.compile(r"^\s*<@!?(\d+)>\s*")


def strip_target_mention(arg: str) -> tuple[Optional[int], str]:
    """Ambil ID mention target di awal argumen dan sisa teks setelahnya."""
    text = arg or ""
    match = TARGET_MENTION_RE.match(text)
    if not match:
        return None, text.strip()
    return int(match.group(1)), text[match.end() :].strip()


async def require_target_mention(
    bot, message: discord.Message, arg: str, example: str
) -> tuple[bool, str]:
    """Validasi command yang wajib menyebut karakter target lewat mention."""
    target_id, rest = strip_target_mention(arg)
    if target_id is None:
        await message.reply(
            f"*Targetkan ke karakter dulu lewat mention, contoh: `{example}`*"
        )
        return False, ""

    bot_user = getattr(bot, "user", None)
    bot_id = getattr(bot_user, "id", None)
    if bot_id is not None and int(bot_id) != target_id:
        await message.reply("*Mention target bukan karakter ini. Pilih karakter yang sesuai.*")
        return False, ""
    return True, rest
