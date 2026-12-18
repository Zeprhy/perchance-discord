from __future__ import annotations

import inspect

import discord

EXAMPLES = {
    "!ooc": "!ooc siapa nama asli karakter ini?",
    "!timeskip": "!timeskip 2 jam kemudian, malam hari",
    "!scene": "!scene pindah ke atap sekolah saat senja",
}


def _perbarui_world_state(bot, **fields) -> None:
    session = getattr(bot, "session", None)
    setter = getattr(session, "set_world_state", None)
    if callable(setter):
        try:
            setter(**fields)
        except Exception:
            pass


async def _perbarui_field_sesi(bot, nama_method: str, value: str) -> bool:
    session = getattr(bot, "session", None)
    setter = getattr(session, nama_method, None)
    if not callable(setter):
        return False
    result = setter(value)
    if inspect.isawaitable(result):
        await result
    return True


async def handle_customization_command(bot, message: discord.Message, cmd: str, arg: str) -> None:
    char_name = bot.card["name"]
    clean = " ".join((arg or "").split())[:100].strip()

    if cmd == "!outfit":
        if not clean:
            session = getattr(bot, "session", None)
            current = getattr(session, "outfit", "") or "default"
            await message.reply(
                f"*Outfit {char_name} saat ini: **{current}**.*\n"
                "*Contoh: `!outfit seragam sekolah`*"
            )
            return
        if not await _perbarui_field_sesi(bot, "set_outfit", clean):
            await message.reply("*Gagal memperbarui outfit karakter.*")
            return
        await message.reply(f"*Outfit {char_name} diperbarui → **{clean}**.*")
        return

    if cmd == "!mode":
        if not clean:
            session = getattr(bot, "session", None)
            current = getattr(session, "mode", "") or "normal"
            await message.reply(
                f"*Mode {char_name} saat ini: **{current}**.*\n"
                "*Contoh: `!mode lembut dan perhatian`*"
            )
            return
        if not await _perbarui_field_sesi(bot, "set_mode", clean):
            await message.reply("*Gagal memperbarui mode karakter.*")
            return
        await message.reply(f"*Mode {char_name} diperbarui → **{clean}**.*")


async def handle_roleplay_command(
    bot,
    message: discord.Message,
    cmd: str,
    arg: str,
    user_name: str,
    user_persona: str,
) -> None:
    if not arg:
        await message.reply(f"*Contoh penggunaan: `{EXAMPLES[cmd]}`*")
        return

    if cmd == "!ooc":
        prompt_text = (
            f"[OOC QUESTION: {arg}. Jawab langsung dan singkat secara Out Of Character "
            "dalam Bahasa Indonesia tanpa format roleplay.]"
        )
        await bot.kirim_dan_balas(message, prompt_text, user_name, user_persona, format_rp=False)
    elif cmd == "!timeskip":
        _perbarui_world_state(bot, time_of_day=arg)
        prompt_text = (
            f"[TIME SKIP: Waktu berlalu ({arg}). Lanjutkan roleplay dengan reaksi natural "
            f"{bot.card['name']} pada waktu yang baru.]"
        )
        await bot.kirim_dan_balas(message, prompt_text, user_name, user_persona, format_rp=True)
    elif cmd == "!scene":
        _perbarui_world_state(bot, location=arg, atmosphere=arg)
        prompt_text = (
            f"[SCENE CHANGE: Latar/situasi berubah menjadi ({arg}). Lanjutkan roleplay "
            "sesuai suasana baru ini.]"
        )
        await bot.kirim_dan_balas(message, prompt_text, user_name, user_persona, format_rp=True)
