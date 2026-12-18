import asyncio
import discord
import httpx


HELP_TEXT = (
    "**Daftar Perintah Bot:**\n"
    "• **`!clear`** — Menghapus seluruh chat di Discord + mereset chat & memori AI sampai bersih.\n"
    "• **`!sweep`** — Menghapus seluruh chat di Discord & membuka sesi chat baru, tapi **memori AI tetap disimpan**.\n"
    "• **`!reset`** — Mereset obrolan AI di bridge tanpa menghapus chat di Discord.\n"
    "• **`!help`** — Menampilkan daftar fitur dan kegunaannya."
)


async def _bersihkan_discord_channel(bot: discord.Client, channel: discord.abc.Messageable) -> tuple[int, bool]:
    """Menghapus pesan di channel Discord. Return: (jumlah_terhapus, penuh_atau_parsial)."""
    if not isinstance(channel, discord.DMChannel) and hasattr(channel, "purge") and getattr(channel, "guild", None):
        perms = channel.permissions_for(channel.guild.me)
        if perms.manage_messages and perms.read_message_history:
            deleted = await channel.purge(limit=200)
            return len(deleted), True

    # Fallback jika di DM atau bot tidak punya izin Manage Messages (hanya bisa hapus pesan bot sendiri)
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


async def handle_feature_command(
    bot,
    message: discord.Message,
    cmd: str,
    user_name: str,
    is_targeted: bool,
    is_primary: bool,
) -> bool:
    """Mengembalikan True jika pesan adalah perintah fitur dan sudah ditangani."""
    if cmd not in ("!help", "!clear", "!sweep"):
        return False

    # Jika tidak mention/panggil bot tertentu, hanya bot utama yang membalas !help / purge channel
    should_touch_discord = is_targeted or is_primary

    if cmd == "!help":
        if should_touch_discord:
            embed = discord.Embed(description=HELP_TEXT, color=0x2B2D31)
            await message.reply(embed=embed)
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

        if should_touch_discord:
            deleted_count, full_purge = await _bersihkan_discord_channel(bot, message.channel)
            note = (
                f"*Chat Discord ({deleted_count} pesan) dan seluruh memori AI telah dibersihkan.*"
                if full_purge
                else f"*Memori AI dibersihkan & {deleted_count} pesan bot dihapus (beri izin `Manage Messages` agar pesan user ikut terhapus).*"
            )
            await message.channel.send(note, delete_after=6)
        return True

    if cmd == "!sweep":
        saved_memory = ""
        async with bot._session_lock:
            old_chat_id = bot.state.get("chat_id")
            remote_char_id = bot.state.get("remote_char_id")

            if old_chat_id:
                saved_memory = await bot.bridge.ambil_dan_ringkas_memori(old_chat_id)
                try:
                    await bot.bridge.hapus_chat(old_chat_id)
                except httpx.HTTPError:
                    pass

            if remote_char_id:
                new_chat_id = await bot.bridge.buat_chat(
                    remote_char_id,
                    f"Discord-{bot.char_data['name']}",
                    user_name,
                )
                bot.state["chat_id"] = new_chat_id
                if saved_memory:
                    await bot.bridge.simpan_memori(new_chat_id, saved_memory)
            else:
                bot.state.pop("chat_id", None)

            bot.simpan_state()

        if should_touch_discord:
            deleted_count, full_purge = await _bersihkan_discord_channel(bot, message.channel)
            mem_status = "memori AI tetap tersimpan" if saved_memory else "sesi chat direset (belum ada memori)"
            note = (
                f"*Sweep selesai: {deleted_count} pesan dibersihkan, {mem_status}.*"
                if full_purge
                else f"*Sweep selesai: {deleted_count} pesan bot dihapus, {mem_status} (izin `Manage Messages` tidak aktif).*"
            )
            await message.channel.send(note, delete_after=6)
        return True

    return False