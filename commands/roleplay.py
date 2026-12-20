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
    if cmd == "!scene":
        await _handle_scene_command(bot, message, arg, user_name, user_persona)
        return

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


async def _handle_scene_command(
    bot,
    message: discord.Message,
    arg: str,
    user_name: str,
    user_persona: str,
) -> None:
    """Atur atau tampilkan scene adegan bersama per channel.

    Tanpa argumen: tampilkan konteks scene saat ini (tidak memanggil kirim_dan_balas).
    Dengan argumen: parse ``lokasi | waktu | suasana`` (atau teks tunggal), perbarui
    scene bersama + world_state responder, lalu kirim prompt [SCENE CHANGE].
    """
    group = getattr(bot, "group", None)
    scene_fn = getattr(group, "scene_context", None) if group is not None else None

    clean_arg = " ".join((arg or "").split())
    if not clean_arg:
        context = ""
        if callable(scene_fn):
            try:
                context = scene_fn(message.channel) or ""
            except Exception:
                context = ""
        if context:
            await message.reply(context)
        else:
            await message.reply(f"*Contoh penggunaan: `{EXAMPLES['!scene']}`*")
        return

    parts = [part.strip() for part in arg.split("|")]
    location = parts[0] if parts and parts[0] else ""
    time_of_day = parts[1] if len(parts) > 1 else ""
    atmosphere = parts[2] if len(parts) > 2 else ""
    if not location and not time_of_day and not atmosphere:
        # Teks tunggal tanpa pemisah: gunakan sebagai lokasi dan suasana.
        location = clean_arg
        atmosphere = clean_arg

    fields = {}
    if location:
        fields["location"] = location
    if time_of_day:
        fields["time_of_day"] = time_of_day
    if atmosphere:
        fields["atmosphere"] = atmosphere

    if group is not None:
        set_fn = getattr(group, "set_scene", None)
        if callable(set_fn):
            try:
                set_fn(message.channel, **fields)
            except Exception:
                pass
    _perbarui_world_state(bot, **fields)

    desc = ", ".join(f"{key}={value}" for key, value in fields.items()) or clean_arg
    prompt_text = (
        f"[SCENE CHANGE: {desc}. Lanjutkan roleplay sesuai suasana baru ini.]"
    )
    await bot.kirim_dan_balas(message, prompt_text, user_name, user_persona, format_rp=True)
