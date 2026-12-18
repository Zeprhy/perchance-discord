from __future__ import annotations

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
