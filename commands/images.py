from __future__ import annotations

import io
import logging

import discord
import httpx

from core.card import ganti_placeholder

logger = logging.getLogger(__name__)


def _rapikan(teks: str, limit: int) -> str:
    return " ".join((teks or "").split())[:limit].strip()


async def _kumpulkan_riwayat(
    bot, message: discord.Message, chat_id: str | None, limit: int = 6
) -> list[str]:
    riwayat: list[str] = []
    if chat_id:
        msgs = await bot.bridge.ambil_pesan_terakhir(chat_id, limit=limit)
        for msg in msgs:
            speaker = msg.get("speaker") or msg.get("name") or msg.get("role") or "Unknown"
            teks = (msg.get("content") or msg.get("text") or "").strip()
            if teks:
                riwayat.append(f"{speaker}: {teks}")

    if not riwayat:
        async for msg in message.channel.history(limit=limit):
            if msg.id == message.id or msg.content.strip().startswith("!"):
                continue
            if msg.content.strip():
                riwayat.append(f"{msg.author.display_name}: {msg.content.strip()}")
        riwayat.reverse()
    return riwayat


def _susun_prompt_visual(bot, riwayat: list[str]) -> str:
    """Susun prompt gambar langsung dari kartu + kejadian terkini (tanpa LLM tambahan)."""
    card = bot.card
    char_name = card["name"]
    description = _rapikan(
        ganti_placeholder(card.get("description") or "", char_name, ""), 400
    )
    personality = _rapikan(card.get("personality") or "", 200)
    scenario = _rapikan(card.get("scenario") or "", 250)
    first_mes = _rapikan(card.get("first_mes") or "", 250)
    recent_rp = _rapikan(" ".join(riwayat[-2:]) if riwayat else first_mes, 450)

    parts = [f"Anime illustration of {char_name}"]
    if description:
        parts.append(f"character appearance: {description}")
    if personality:
        parts.append(f"personality: {personality}")
    if scenario:
        parts.append(f"setting: {scenario}")
    if recent_rp:
        parts.append(f"current scene: {recent_rp}")
    parts.append("high quality anime art, expressive, detailed lighting")
    return ", ".join(parts)[:1200]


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
            detail = ""
            try:
                data = exc.response.json()
                if isinstance(data, dict):
                    detail = str(data.get("detail") or "").strip()
            except Exception:
                detail = (exc.response.text or "").strip()
            suffix = f" — {detail[:200]}" if detail else ""
            logger.warning(
                "[IMAGINE] Bridge HTTP %s: %s",
                exc.response.status_code,
                detail or exc.response.text[:300],
            )
            await message.reply(
                f"*(Gagal generate gambar: HTTP {exc.response.status_code}{suffix})*"
            )
        except Exception as exc:
            logger.warning("[IMAGINE] Gagal generate gambar: %s", exc)
            await message.reply(f"*(Gagal generate gambar: {type(exc).__name__})*")


async def kirim_imagine(bot, message: discord.Message) -> None:
    """Logika bersama !imagine dan tombol 🖼️ Imagine."""
    async with bot.turn_lock:
        chat_id = bot.session.chat_id
        riwayat = await _kumpulkan_riwayat(bot, message, chat_id)
        prompt_final = _susun_prompt_visual(bot, riwayat)
        await _kirim_hasil_gambar(
            message, chat_id, bot.bridge, prompt_final, "*Ilustrasi kejadian saat ini:*"
        )


async def handle_imagine(bot, message: discord.Message) -> None:
    await kirim_imagine(bot, message)


async def handle_generate_image(bot, message: discord.Message, arg: str) -> None:
    if not arg:
        await message.reply(
            "*Contoh penggunaan: `!generate_image gadis anime di kafe malam hari hujan`*"
        )
        return

    async with bot.turn_lock:
        chat_id = bot.session.chat_id
        await _kirim_hasil_gambar(message, chat_id, bot.bridge, arg, f"*{arg}*")
