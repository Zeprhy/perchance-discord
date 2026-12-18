import asyncio
import io
import discord
import httpx

from .actions import handle_action_command
from design.help_design import build_help_embed
from prompt_loader import save_user_persona

GLOBAL_COMMANDS = {"!help", "!clear", "!sweep", "!persona"}
ALL_COMMANDS = GLOBAL_COMMANDS | {
    "!reset",
    "!profile",
    "!imagine",
    "!generate_image",
    "!ooc",
    "!timeskip",
    "!scene",
}


async def _bersihkan_discord_channel(bot: discord.Client, channel: discord.abc.Messageable) -> tuple[int, bool]:
    if not isinstance(channel, discord.DMChannel) and hasattr(channel, "purge") and getattr(channel, "guild", None):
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


async def _reset_chat_only(bot, user_name: str, keep_memory: bool) -> str:
    """Helper DRY untuk !reset dan !sweep."""
    saved_memory = ""
    async with bot._session_lock:
        old_chat_id = bot.state.get("chat_id")
        remote_char_id = bot.state.get("remote_char_id")

        if old_chat_id:
            if keep_memory:
                saved_memory = await bot.bridge.ambil_dan_ringkas_memori(old_chat_id)
            try:
                await bot.bridge.hapus_chat(old_chat_id)
            except httpx.HTTPError:
                pass

        if remote_char_id:
            try:
                new_chat_id = await bot.bridge.buat_chat(
                    remote_char_id,
                    f"Discord-{bot.char_data['name']}",
                    user_name,
                )
                bot.state["chat_id"] = new_chat_id
                if keep_memory and saved_memory:
                    await bot.bridge.simpan_memori(new_chat_id, saved_memory)
            except httpx.HTTPStatusError as e:
                if e.response.status_code == 404:
                    bot.state.pop("remote_char_id", None)
                    bot.state.pop("chat_id", None)
                    bot.state["synced_lore_sigs"] = []
                else:
                    raise
        else:
            bot.state.pop("chat_id", None)

        bot.simpan_state()
    return saved_memory


async def _buat_prompt_kejadian_sekarang(bot, message: discord.Message, chat_id: str | None) -> str:
    """Mengambil seluruh konteks kejadian saat ini (karakter, tempat, waktu, ekspresi, aksi, suasana)."""
    riwayat: list[str] = []

    if chat_id:
        msgs = await bot.bridge.ambil_pesan_terakhir(chat_id, limit=6)
        for m in msgs:
            speaker = m.get("name") or m.get("role") or "Unknown"
            teks = (m.get("content") or m.get("text") or "").strip()
            if teks:
                riwayat.append(f"{speaker}: {teks}")

    if not riwayat:
        async for m in message.channel.history(limit=6):
            if m.id == message.id or m.content.strip().startswith("!"):
                continue
            if m.content.strip():
                riwayat.append(f"{m.author.display_name}: {m.content.strip()}")
        riwayat.reverse()

    char_name = bot.char_data["name"]
    char_desc = (bot.char_data.get("description") or "").strip()[:350]
    scenario = (bot.char_data.get("scenario") or "").strip()[:250]
    first_mes = (bot.char_data.get("first_mes") or "").strip()[:250]
    recent_rp = "\n".join(riwayat) if riwayat else first_mes

    konteks = (
        f"Character Name: {char_name}\n"
        f"Character Appearance & Traits: {char_desc}\n"
        f"Setting / Scenario: {scenario}\n"
        f"Latest Roleplay Events (most recent at bottom):\n{recent_rp}"
    )

    try:
        visual_prompt = await bot.bridge.susun_prompt_gambar(konteks)
        if visual_prompt:
            return visual_prompt
    except Exception:
        pass

    # Fallback jika ScenePainter gagal
    ringkas = " ".join(riwayat[-2:])[:300] if riwayat else scenario
    return f"Anime illustration of {char_name}, {char_desc[:150]}, current scene: {ringkas}"


async def _kirim_hasil_gambar(
    message: discord.Message,
    chat_id: str | None,
    bridge,
    prompt_final: str,
    caption: str,
) -> None:
    """Helper DRY untuk !imagine dan !generate_image."""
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
        except httpx.HTTPStatusError as e:
            await message.reply(f"*(Gagal generate gambar: HTTP {e.response.status_code}.)*")
        except Exception as e:
            await message.reply(f"*(Gagal generate gambar: {type(e).__name__}.)*")


async def handle_feature_command(
    bot,
    message: discord.Message,
    cmd: str,
    arg: str,
    user_name: str,
    user_persona: str,
    is_targeted: bool,
    is_primary: bool,
) -> bool:
    if cmd not in ALL_COMMANDS:
        return await handle_action_command(
            bot=bot,
            message=message,
            cmd=cmd,
            arg=arg,
            user_name=user_name,
            user_persona=user_persona,
            is_targeted=is_targeted,
            is_primary=is_primary,
        )

    if cmd not in GLOBAL_COMMANDS and not (is_targeted or is_primary):
        return True

    should_reply_ui = is_targeted or is_primary

    if cmd == "!help":
        if should_reply_ui:
            await message.reply(embed=build_help_embed())
        return True

    if cmd == "!persona":
        if should_reply_ui:
            if not arg:
                desc_txt = user_persona or "*(belum diisi)*"
                embed = discord.Embed(
                    title="User Persona Aktif",
                    description=f"**Nama:** {user_name}\n**Deskripsi:** {desc_txt}",
                    color=0x2B2D31,
                )
                embed.set_footer(text="Ubah cepat: !persona Nama | Deskripsi baru")
                await message.reply(embed=embed)
            else:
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
        return True

    if cmd == "!clear":
        async with bot._session_lock:
            old_chat_id = bot.state.get("chat_id")
            if old_chat_id:
                try:
                    await bot.bridge.hapus_chat(old_chat_id)
                except httpx.HTTPError:
                    pass
            bot.state.pop("remote_char_id", None)
            bot.state.pop("chat_id", None)
            bot.state["synced_lore_sigs"] = []
            bot.simpan_state()

        if should_reply_ui:
            deleted_count, full_purge = await _bersihkan_discord_channel(bot, message.channel)
            note = (
                f"*Chat Discord ({deleted_count} pesan) dan seluruh memori AI telah dibersihkan.*"
                if full_purge
                else f"*Memori AI dibersihkan & {deleted_count} pesan bot dihapus (beri izin `Manage Messages` agar pesan user ikut terhapus).*"
            )
            await message.channel.send(note, delete_after=6)
        return True

    if cmd == "!sweep":
        saved_memory = await _reset_chat_only(bot, user_name, keep_memory=True)
        if should_reply_ui:
            deleted_count, full_purge = await _bersihkan_discord_channel(bot, message.channel)
            mem_status = "memori AI tetap tersimpan" if saved_memory else "sesi chat direset (belum ada memori)"
            note = (
                f"*Sweep selesai: {deleted_count} pesan dibersihkan, {mem_status}.*"
                if full_purge
                else f"*Sweep selesai: {deleted_count} pesan bot dihapus, {mem_status} (izin `Manage Messages` tidak aktif).*"
            )
            await message.channel.send(note, delete_after=6)
        return True

    if cmd == "!reset":
        await _reset_chat_only(bot, user_name, keep_memory=False)
        await message.reply(f"*Ingatan obrolan {bot.char_data['name']} telah di-reset.*")
        return True

    if cmd == "!profile":
        chat_id = bot.state.get("chat_id")
        memory_text = await bot.bridge.ambil_memori(chat_id) if chat_id else ""
        desc = (bot.char_data.get("description") or "-").strip()
        if len(desc) > 260:
            desc = desc[:257] + "..."

        embed = discord.Embed(title=bot.char_data["name"], description=desc, color=0x2B2D31)
        embed.add_field(name="User Aktif", value=user_name, inline=True)
        embed.add_field(name="Lorebook", value=f"{len(bot.char_data.get('lorebook', []))} entri", inline=True)
        embed.add_field(name="Trigger", value=", ".join(bot.trigger_names) or "-", inline=False)
        embed.add_field(
            name="Memori AI",
            value=(memory_text[:400] + "..." if len(memory_text) > 400 else memory_text) or "*(belum ada memori)*",
            inline=False,
        )
        file = discord.File(bot.png_path, filename="char.png")
        embed.set_thumbnail(url="attachment://char.png")
        await message.reply(embed=embed, file=file)
        return True

    if cmd == "!imagine":
        chat_id = bot.state.get("chat_id")
        prompt_final = await _buat_prompt_kejadian_sekarang(bot, message, chat_id)
        await _kirim_hasil_gambar(message, chat_id, bot.bridge, prompt_final, "*Ilustrasi kejadian saat ini:*")
        return True

    if cmd == "!generate_image":
        if not arg:
            await message.reply("*Contoh penggunaan: `!generate_image gadis anime di kafe malam hari hujan`*")
            return True
        chat_id = bot.state.get("chat_id")
        await _kirim_hasil_gambar(message, chat_id, bot.bridge, arg, f"*{arg}*")
        return True

    if not arg:
        contoh = {
            "!ooc": "!ooc siapa nama asli karakter ini?",
            "!timeskip": "!timeskip 2 jam kemudian, malam hari",
            "!scene": "!scene pindah ke atap sekolah saat senja",
        }[cmd]
        await message.reply(f"*Contoh penggunaan: `{contoh}`*")
        return True

    if cmd == "!ooc":
        prompt_text = f"[OOC QUESTION: {arg}. Jawab langsung dan singkat secara Out Of Character dalam Bahasa Indonesia tanpa format roleplay.]"
        await bot.kirim_dan_balas(message, prompt_text, user_name, user_persona, format_rp=False)
    elif cmd == "!timeskip":
        prompt_text = f"[TIME SKIP: Waktu berlalu ({arg}). Lanjutkan roleplay dengan reaksi natural {bot.char_data['name']} pada waktu yang baru.]"
        await bot.kirim_dan_balas(message, prompt_text, user_name, user_persona, format_rp=True)
    elif cmd == "!scene":
        prompt_text = f"[SCENE CHANGE: Latar/situasi berubah menjadi ({arg}). Lanjutkan roleplay sesuai suasana baru ini.]"
        await bot.kirim_dan_balas(message, prompt_text, user_name, user_persona, format_rp=True)

    return True