from __future__ import annotations

import io
import logging

import discord
import httpx

logger = logging.getLogger(__name__)


def _fallback_prompt(bot, riwayat: list[str]) -> str:
    char_name = bot.card["name"]
    char_desc = (bot.card.get("description") or "").strip()
    scenario = (bot.card.get("scenario") or "").strip()
    ringkas = " ".join(riwayat[-2:])[:300] if riwayat else scenario
    return f"Anime illustration of {char_name}, {char_desc[:150]}, current scene: {ringkas}"


async def _buat_prompt_kejadian_sekarang(bot, message: discord.Message, chat_id: str | None) -> str:
    """Mengambil konteks kejadian saat ini lalu mengubahnya jadi prompt visual."""
    riwayat: list[str] = []

    if chat_id:
        msgs = await bot.bridge.ambil_pesan_terakhir(chat_id, limit=6)
        for msg in msgs:
            speaker = msg.get("name") or msg.get("role") or "Unknown"
            teks = (msg.get("content") or msg.get("text") or "").strip()
            if teks:
                riwayat.append(f"{speaker}: {teks}")

    if not riwayat:
        async for msg in message.channel.history(limit=6):
            if msg.id == message.id or msg.content.strip().startswith("!"):
                continue
            if msg.content.strip():
                riwayat.append(f"{msg.author.display_name}: {msg.content.strip()}")
        riwayat.reverse()

    char_name = bot.card["name"]
    char_desc = (bot.card.get("description") or "").strip()[:350]
    scenario = (bot.card.get("scenario") or "").strip()[:250]
    first_mes = (bot.card.get("first_mes") or "").strip()[:250]
    recent_rp = "\n".join(riwayat) if riwayat else first_mes

    konteks = (
        f"Character Name: {char_name}\n"
        f"Character Appearance & Traits: {char_desc}\n"
        f"Setting / Scenario: {scenario}\n"
        f"Latest Roleplay Events (most recent at bottom):\n{recent_rp}"
    )

    try:
        visual_prompt = await bot.painter.prompt_from_context(konteks)
        if visual_prompt:
            return visual_prompt
    except Exception as exc:
        logger.warning("[IMAGINE %s] ScenePainter gagal: %s", char_name, exc)

    return _fallback_prompt(bot, riwayat)


async def _kirim_hasil_gambar(
    message: discord.Message,
    chat_id: str | None,
    bridge,
    prompt_final: str,
    caption: str,
) -> None:
    async with message.channel.typing():
        try:
            img_bytes, img_url = await bridge.generate_image(chat_id, prompt_final)
            if img_bytes:
                file = discord.File(io.BytesIO(img_bytes), filename="imagine.png")
                await message.reply(content=caption, file=file)
            elif img_url:
                await message.reply(f"{caption}\n{img_url}")
            else:
                await message.reply("*(Gambar tidak tersedia dari server bridge.)*")
        except httpx.HTTPStatusError as exc:
            await message.reply(f"*(Gagal generate gambar: HTTP {exc.response.status_code}.)*")
        except Exception as exc:
            await message.reply(f"*(Gagal generate gambar: {type(exc).__name__}.)*")


async def handle_imagine(bot, message: discord.Message) -> None:
    async with bot.turn_lock:
        chat_id = bot.session.chat_id
        prompt_final = await _buat_prompt_kejadian_sekarang(bot, message, chat_id)
        await _kirim_hasil_gambar(
            message, chat_id, bot.bridge, prompt_final, "*Ilustrasi kejadian saat ini:*"
        )


async def handle_generate_image(bot, message: discord.Message, arg: str) -> None:
    if not arg:
        await message.reply(
            "*Contoh penggunaan: `!generate_image gadis anime di kafe malam hari hujan`*"
        )
        return

    async with bot.turn_lock:
        chat_id = bot.session.chat_id
        await _kirim_hasil_gambar(message, chat_id, bot.bridge, arg, f"*{arg}*")
