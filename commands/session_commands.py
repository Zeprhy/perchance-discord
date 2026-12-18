from __future__ import annotations

import asyncio
import logging

import discord
import httpx

from core.affinity import format_affinity, format_world_state
from core.prompts import save_user_persona
from ui.formatter import get_embed_color
from ui.help import build_help_embed

logger = logging.getLogger(__name__)


async def _bersihkan_discord_channel(
    bot: discord.Client, channel: discord.abc.Messageable
) -> tuple[int, bool]:
    if (
        not isinstance(channel, discord.DMChannel)
        and hasattr(channel, "purge")
        and getattr(channel, "guild", None)
    ):
        perms = channel.permissions_for(channel.guild.me)
        if perms.manage_messages and perms.read_message_history:
            deleted = await channel.purge(limit=200)
            return len(deleted), True

    count = 0
    async for msg in channel.history(limit=100):
        if msg.author == bot.user:
            try:
                await msg.delete()
                count += 1
                await asyncio.sleep(0.25)
            except Exception:
                pass
    return count, False


async def handle_help(message: discord.Message) -> None:
    await message.reply(embed=build_help_embed())


async def handle_persona(
    message: discord.Message, arg: str, user_name: str, user_persona: str
) -> None:
    if not arg:
        desc_txt = user_persona or "*(belum diisi)*"
        embed = discord.Embed(
            title="User Persona Aktif",
            description=f"**Nama:** {user_name}\n**Deskripsi:** {desc_txt}",
            color=get_embed_color(),
        )
        embed.set_footer(text="Ubah cepat: !persona Nama | Deskripsi baru")
        await message.reply(embed=embed)
        return

    if "|" in arg:
        new_name, new_desc = [p.strip() for p in arg.split("|", 1)]
        final_name = new_name or user_name
        final_desc = new_desc or user_persona
    else:
        final_name = arg
        final_desc = user_persona

    save_user_persona(final_name, final_desc)
    await message.reply(
        f"*UserPersona diperbarui → Nama: **{final_name}**"
        + (f" | Deskripsi: {final_desc}" if final_desc else "")
        + ".*"
    )


async def handle_clear(bot, message: discord.Message, respond: bool) -> None:
    async with bot.turn_lock:
        await bot.session.clear()

    if not respond:
        return

    deleted_count, full_purge = await _bersihkan_discord_channel(bot, message.channel)
    note = (
        f"*Chat Discord ({deleted_count} pesan) dan seluruh memori AI telah dibersihkan.*"
        if full_purge
        else (
            f"*Memori AI dibersihkan & {deleted_count} pesan bot dihapus "
            "(beri izin `Manage Messages` agar pesan user ikut terhapus).*"
        )
    )
    await message.channel.send(note, delete_after=6)


async def handle_sweep(
    bot, message: discord.Message, user_name: str, respond: bool
) -> None:
    async with bot.turn_lock:
        summary, memory_saved = await bot.session.reset_chat(user_name, keep_memory=True)

    if not respond:
        return

    deleted_count, full_purge = await _bersihkan_discord_channel(bot, message.channel)
    if memory_saved:
        mem_status = "memori AI tetap tersimpan"
    elif summary:
        mem_status = "ringkasan memori gagal dipulihkan"
    else:
        mem_status = "sesi chat direset (belum ada memori)"

    note = (
        f"*Sweep selesai: {deleted_count} pesan dibersihkan, {mem_status}.*"
        if full_purge
        else (
            f"*Sweep selesai: {deleted_count} pesan bot dihapus, {mem_status} "
            "(izin `Manage Messages` tidak aktif).*"
        )
    )
    await message.channel.send(note, delete_after=6)


async def handle_reset(bot, message: discord.Message, user_name: str) -> None:
    async with bot.turn_lock:
        await bot.session.reset_chat(user_name, keep_memory=False)
    await message.reply(f"*Ingatan obrolan {bot.card['name']} telah di-reset.*")


async def handle_profile(bot, message: discord.Message, user_name: str) -> None:
    memory_text = await bot.session.memory()
    desc = (bot.card.get("description") or "-").strip()
    if len(desc) > 260:
        desc = desc[:257] + "..."

    affinity_score = 0
    world_state: dict = {}
    if hasattr(bot.session, "affinity"):
        affinity_score = bot.session.affinity
    elif isinstance(getattr(bot.session, "state", None), dict):
        affinity_score = bot.session.state.get("affinity", 0)
    if hasattr(bot.session, "world_state"):
        world_state = bot.session.world_state
    elif isinstance(getattr(bot.session, "state", None), dict):
        world_state = bot.session.state.get("world_state") or {}

    embed = discord.Embed(title=bot.card["name"], description=desc, color=get_embed_color())
    embed.add_field(name="User Aktif", value=user_name, inline=True)
    embed.add_field(
        name="Lorebook", value=f"{len(bot.card.get('lorebook', []))} entri", inline=True
    )
    embed.add_field(name="Trigger", value=", ".join(bot.trigger_names) or "-", inline=False)
    embed.add_field(name="Affinity", value=format_affinity(affinity_score), inline=True)
    embed.add_field(name="World State", value=format_world_state(world_state), inline=False)
    embed.add_field(
        name="Memori AI",
        value=(memory_text[:400] + "..." if len(memory_text) > 400 else memory_text)
        or "*(belum ada memori)*",
        inline=False,
    )

    file = discord.File(bot.png_path, filename="char.png")
    embed.set_thumbnail(url="attachment://char.png")
    await message.reply(embed=embed, file=file)
