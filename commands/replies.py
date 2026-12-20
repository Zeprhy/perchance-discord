from __future__ import annotations

import logging
from typing import Any, Optional

import discord
import httpx

from core.bridge_client import BridgeGenerationError
from ui.formatter import (
    edit_formatted_message,
    embed_color_for_session,
    send_formatted_reply,
)

logger = logging.getLogger(__name__)


def _status_code(exc: Exception) -> Optional[int]:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code
    if isinstance(exc, BridgeGenerationError):
        return exc.status_code
    return None


async def _reply_error(message: discord.Message, exc: Exception) -> None:
    status = _status_code(exc)
    if status == 404:
        text = "*Sesi remote karakter tidak ditemukan. Kirim pesan biasa agar sesi dibuat ulang.*"
    elif status == 429:
        text = "*(Perchance sedang sibuk/rate limit. Coba lagi beberapa detik.)*"
    elif status in (502, 503):
        text = "*(Perchance gagal memproses. Coba lagi atau restart Edge/bridge.)*"
    elif isinstance(exc, httpx.ReadTimeout):
        text = "*(Server terlalu lama merespons. Coba lagi.)*"
    elif isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
        text = "*(Gagal terhubung ke server perchance-chat-api di port 8000.)*"
    else:
        logger.warning("[REPLY COMMAND] Gagal: %s", exc)
        text = f"*(Gagal memproses perintah: {type(exc).__name__})*"
    await message.reply(text)


async def _target_balasan_terakhir(bot: Any, channel: Any):
    cache = getattr(bot, "_last_reply_messages", {})
    channel_id = getattr(channel, "id", 0)
    cached = cache.get(channel_id)
    if cached is not None:
        return cached
    if bot.user is None:
        return None
    try:
        async for msg in channel.history(limit=30):
            if getattr(msg.author, "id", None) != bot.user.id:
                continue
            embeds = getattr(msg, "embeds", None) or []
            if any(
                getattr(embed, "title", None) == "Panduan Perintah Bot RP"
                for embed in embeds
            ):
                continue
            return msg
    except Exception:
        return None
    return None


async def _edit_atau_kirim(
    bot: Any,
    message: discord.Message,
    teks: str,
    *,
    fallback_teks: Optional[str] = None,
) -> None:
    target = await _target_balasan_terakhir(bot, message.channel)
    embed_color = embed_color_for_session(getattr(bot, "session", None))
    if target is not None:
        try:
            if await edit_formatted_message(target, teks, embed_color=embed_color):
                getattr(bot, "_last_reply_messages", {})[getattr(message.channel, "id", 0)] = target
                return
            try:
                await target.delete()
            except Exception:
                pass
        except Exception:
            pass
    sent = await send_formatted_reply(
        message, fallback_teks or teks, embed_color=embed_color
    )
    if sent is not None and hasattr(bot, "_last_reply_messages"):
        bot._last_reply_messages[getattr(message.channel, "id", 0)] = sent


def _cancel_active_generation(bot: Any) -> None:
    bridge = getattr(bot, "bridge", None)
    session = getattr(bot, "session", None)
    chat_id = getattr(session, "chat_id", None)
    cancel = getattr(bridge, "cancel_active", None)
    if chat_id and callable(cancel):
        try:
            cancel(chat_id)
        except Exception:
            pass


async def handle_regenerate(
    bot: Any, message: discord.Message, user_name: str, user_persona: str
) -> None:
    _cancel_active_generation(bot)
    async with bot.turn_lock:
        try:
            balasan = await bot.session.regenerate_last(user_name, user_persona)
        except Exception as exc:
            await _reply_error(message, exc)
            return

    if balasan is None:
        await message.reply("*Belum ada balasan karakter yang bisa di-regenerate.*")
        return
    if not balasan.strip():
        balasan = "*(Tidak ada balasan teks yang diterima dari server bridge.)*"
    await _edit_atau_kirim(bot, message, balasan)


async def handle_continue(
    bot: Any,
    message: discord.Message,
    arg: str,
    user_name: str,
    user_persona: str,
) -> None:
    async with bot.turn_lock:
        try:
            hasil = await bot.session.continue_last(user_name, user_persona, arg)
        except Exception as exc:
            await _reply_error(message, exc)
            return

    if hasil is None:
        await message.reply("*Belum ada balasan karakter yang bisa dilanjutkan.*")
        return
    old_text, merged = hasil
    if merged.strip() == old_text.strip():
        await message.reply("*Tidak ada lanjutan yang dihasilkan.*")
        return
    fallback = merged[len(old_text) :].strip() if old_text and merged.startswith(old_text) else merged
    await _edit_atau_kirim(bot, message, merged, fallback_teks=fallback or merged)


async def handle_edit(
    bot: Any,
    message: discord.Message,
    arg: str,
    user_name: str,
    user_persona: str,
) -> None:
    new_text = arg.strip()
    if not new_text:
        await message.reply(
            "*Contoh penggunaan: `!edit Seika tersenyum lembut sambil menunduk.`*"
        )
        return

    async with bot.turn_lock:
        try:
            edited = await bot.session.edit_last(user_name, user_persona, new_text)
        except Exception as exc:
            await _reply_error(message, exc)
            return

    if not edited:
        await message.reply("*Belum ada balasan karakter yang bisa diedit.*")
        return
    await _edit_atau_kirim(bot, message, new_text)
