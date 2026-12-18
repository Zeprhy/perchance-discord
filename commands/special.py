from __future__ import annotations

import logging
import random

import discord

from commands.targeting import require_target_mention
from core.errors import bridge_error_message
from core.runtime_settings import is_vn_enabled, set_vn_enabled
from ui.formatter import embed_color_for_session
from ui.phone import build_phone_embed

logger = logging.getLogger(__name__)

SPOILER_CHUNK_LIMIT = 1700
TOD_TRUTH_ALIASES = {"truth", "jujur", "benar"}
TOD_DARE_ALIASES = {"dare", "tantangan", "berani"}


def _extra_with_context(bot, user_name: str, instruction: str) -> str:
    session = getattr(bot, "session", None)
    builder = getattr(session, "build_extra_instruction", None)
    if callable(builder):
        try:
            return builder(user_name, instruction)
        except Exception:
            pass
    context_fn = getattr(session, "roleplay_context", None)
    if callable(context_fn):
        try:
            context = context_fn(user_name) or ""
        except Exception:
            context = ""
        if context:
            return f"{context}\n\n{instruction}"
    return instruction


def _spoiler_chunks(text: str, limit: int = SPOILER_CHUNK_LIMIT) -> list[str]:
    clean = " ".join((text or "").split()).replace("||", "|\u200b|")
    if not clean:
        clean = "*(pikiran itu terasa kosong...)*"
    return [clean[i : i + limit] for i in range(0, len(clean), limit)]


async def _send_spoiler(message: discord.Message, title: str, text: str) -> None:
    chunks = _spoiler_chunks(text)
    for index, chunk in enumerate(chunks):
        body = f"||{chunk}||"
        content = f"**{title}**\n{body}" if index == 0 else body
        await message.reply(content)


async def handle_mind_command(
    bot,
    message: discord.Message,
    cmd: str,
    arg: str,
    user_name: str,
    user_persona: str,
) -> None:
    example = f"{cmd} @karakter"
    ok, rest = await require_target_mention(bot, message, arg, example)
    if not ok:
        return

    char_name = bot.card["name"]
    session = bot.session
    focus = f" Fokus tambahan dari user: {rest}." if rest else ""
    instruction = (
        "Balas HANYA dengan isi pikiran batin karakter dalam sudut pandang orang pertama, "
        "jujur, 2-4 kalimat pendek, bahasa Indonesia. Jangan menulis narasi aksi, dialog, "
        "atau penjelasan di luar pikiran."
    )
    extra = _extra_with_context(bot, user_name, instruction)

    try:
        async with bot.turn_lock:
            async with message.channel.typing():
                await session.ensure_ready(user_name, user_persona)
                history = ""
                history_fn = getattr(session, "recent_history_text", None)
                if callable(history_fn):
                    history = await history_fn(limit=8) or ""
                history_block = history or "(belum ada riwayat adegan)"
                full_prompt = (
                    "[MODE BACA PIKIRAN]\n"
                    f"Cuplikan adegan terakhir:\n{history_block}\n\n"
                    f"Tulis isi pikiran dan perasaan batin {char_name} saat ini.{focus}"
                )
                reply = await session.temporary_reply(
                    user_name,
                    user_persona,
                    full_prompt,
                    extra_instruction=extra,
                )
    except Exception as exc:
        logger.warning("[MIND] Gagal membaca pikiran %s: %s", char_name, exc)
        await message.reply(bridge_error_message(exc))
        return

    await _send_spoiler(message, f"Pikiran {char_name}", reply)


async def handle_text_command(
    bot,
    message: discord.Message,
    arg: str,
    user_name: str,
    user_persona: str,
) -> None:
    ok, rest = await require_target_mention(
        bot, message, arg, "!text @karakter halo, apa kabar?"
    )
    if not ok:
        return
    if not rest:
        await message.reply(
            "*Tulis pesan yang mau dikirim, contoh: `!text @karakter halo, apa kabar?`*"
        )
        return

    instruction = (
        "[MODE CHAT HP/SMS] Balas seperti balasan chat HP/SMS: singkat 1-3 kalimat, "
        "gaya obrolan santai, tanpa narasi aksi panjang, tanpa tanda bintang atau format "
        "roleplay. Tetap dalam karakter."
    )
    extra = _extra_with_context(bot, user_name, instruction)
    char_name = bot.card["name"]

    try:
        async with message.channel.typing():
            reply = await bot.generate_reply_only(
                message,
                rest,
                user_name,
                user_persona,
                extra_instruction=extra,
            )
    except Exception as exc:
        logger.warning("[TEXT] Gagal membuat balasan HP %s: %s", char_name, exc)
        await message.reply(bridge_error_message(exc))
        return

    avatar_url = None
    bot_user = getattr(bot, "user", None)
    display_avatar = getattr(bot_user, "display_avatar", None)
    avatar_url = getattr(display_avatar, "url", None)
    if not avatar_url:
        avatar_url = getattr(getattr(bot_user, "avatar", None), "url", None)

    embed = build_phone_embed(
        char_name,
        user_name,
        rest,
        reply or "",
        color=embed_color_for_session(bot.session),
        avatar_url=str(avatar_url) if avatar_url else None,
    )
    await message.reply(embed=embed)


async def handle_vn_command(
    bot,
    message: discord.Message,
    arg: str,
    user_name: str = "",
    user_persona: str = "",
) -> None:
    """Toggle global tombol pilihan Visual Novel (default off)."""
    action = (arg or "").strip().lower()
    if not action:
        status = "ON" if is_vn_enabled() else "OFF"
        await message.reply(
            f"*Mode tombol pilihan VN sedang **{status}**. "
            "Gunakan `!vn on` atau `!vn off`.*"
        )
        return

    if action in {"on", "1", "true", "aktif", "nyala"}:
        set_vn_enabled(True)
        await message.reply(
            "*Mode tombol pilihan VN diaktifkan. Pilihan di balasan RP akan "
            "ditampilkan sebagai tombol.*"
        )
        return

    if action in {"off", "0", "false", "nonaktif", "mati"}:
        set_vn_enabled(False)
        await message.reply(
            "*Mode tombol pilihan VN dimatikan. Pilihan tetap tampil sebagai teks.*"
        )
        return

    await message.reply("*Format: `!vn on` atau `!vn off`.*")


async def handle_tod_command(
    bot,
    message: discord.Message,
    arg: str,
    user_name: str,
    user_persona: str,
) -> None:
    ok, rest = await require_target_mention(
        bot, message, arg, "!tod @karakter [truth/dare]"
    )
    if not ok:
        return

    choice = (rest or "").strip().lower()
    if choice in TOD_TRUTH_ALIASES:
        mode = "truth"
    elif choice in TOD_DARE_ALIASES:
        mode = "dare"
    elif not choice:
        mode = random.choice(("truth", "dare"))
    else:
        await message.reply("*Pilihan hanya `truth` atau `dare`, contoh: `!tod @karakter truth`*")
        return

    char_name = bot.card["name"]
    if mode == "truth":
        detail = (
            "giliran Truth: jawab jujur satu pertanyaan/rahasia pribadi yang relate "
            "dengan adegan atau perasaanmu terhadap user, jangan terlalu berat"
        )
    else:
        detail = (
            "giliran Dare: lakukan satu tantangan ringan, lucu, dan sopan sesuai "
            "karakter, lalu jelaskan aksinya secara singkat"
        )
    prompt = (
        f"[MINIGAME TRUTH OR DARE: {user_name} mengajak {char_name} bermain Truth or Dare. "
        f"Giliran {char_name}, {detail}. Tetap in-character dan natural.]"
    )
    await bot.kirim_dan_balas(
        message, prompt, user_name, user_persona, format_rp=True
    )


async def handle_sleep_command(
    bot,
    message: discord.Message,
    arg: str,
    user_name: str,
    user_persona: str,
) -> None:
    ok, rest = await require_target_mention(bot, message, arg, "!sleep @karakter")
    if not ok:
        return

    char_name = bot.card["name"]
    session = bot.session
    summarize = getattr(session, "summarize_memory", None)
    if callable(summarize):
        try:
            await summarize()
        except Exception as exc:
            logger.warning("[SLEEP] Gagal merangkum memori %s: %s", char_name, exc)

    note = f" Catatan tambahan dari {user_name}: {rest}." if rest else ""
    prompt = (
        f"[ISTIRAHAT MALAM: {user_name} menemani {char_name} bersiap tidur. "
        f"{char_name} mengantuk dan akan beristirahat.{note} "
        "Berikan ucapan selamat tidur yang hangat dan singkat, lalu akhiri adegan malam ini.]"
    )
    await bot.kirim_dan_balas(
        message, prompt, user_name, user_persona, format_rp=True
    )

    apply_sleep = getattr(session, "apply_sleep", None)
    if callable(apply_sleep):
        try:
            await apply_sleep()
        except Exception as exc:
            logger.warning("[SLEEP] Gagal menerapkan efek tidur %s: %s", char_name, exc)
