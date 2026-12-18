from __future__ import annotations

import inspect
import re

import discord

from core.rpg_state import affinity_delta_for_action

# Format: "command": (butuh_item_hadiah, label_aksi, template_default)
ACTION_DEFS: dict[str, tuple[bool, str, str]] = {
    # --- Gift ---
    "!hug": (False, "memeluk", "{user} memeluk {char} dengan hangat dan erat."),
    "!give": (True, "memberi hadiah", "{user} memberikan hadiah berupa '{arg}' kepada {char}."),
    "!pat": (False, "mengelus kepala", "{user} mengelus kepala {char} dengan lembut."),
    "!massage": (False, "memijat", "{user} memijat bahu {char} secara perlahan agar merasa nyaman."),
    "!kiss": (False, "mencium", "{user} mencium {char} dengan lembut."),
    # --- Punishment ---
    "!spank": (False, "menampar/spank", "{user} menampar/memukul pelan (spank) {char} sebagai hukuman."),
    "!squeeze": (False, "meremas", "{user} meremas {char} dengan gemas sebagai hukuman."),
    "!kick": (False, "menendang", "{user} menendang {char} sebagai hukuman."),
}

ACTION_ALIASES: dict[str, str] = {
    "!peluk": "!hug",
    "!beri": "!give",
    "!elus": "!pat",
    "!pijat": "!massage",
    "!cium": "!kiss",
    "!slap": "!spank",
    "!tampar": "!spank",
    "!remas": "!squeeze",
    "!tendang": "!kick",
}

PROMPT_SPLIT_RE = re.compile(r"\bprompt\s*:\s*", flags=re.IGNORECASE)
LEADING_MENTION_RE = re.compile(r"^(?:<@!?\d+>\s*)+")


def _bersihkan_target_dari_arg(bot, arg: str) -> str:
    """Buang mention target dan kata trigger di awal arg (mis. `!give @Seika cookies`)."""
    hasil = LEADING_MENTION_RE.sub("", arg.strip()).strip()
    for name in sorted(bot.trigger_names, key=len, reverse=True):
        pola = rf"^(?<!\w){re.escape(name)}(?!\w)\s*"
        baru = re.sub(pola, "", hasil, count=1, flags=re.IGNORECASE).strip()
        if baru != hasil:
            hasil = baru
            break
    return hasil


def _has_explicit_bot_target(message: discord.Message) -> bool:
    if any(getattr(u, "bot", False) for u in getattr(message, "mentions", []) or []):
        return True
    ref = getattr(message, "reference", None)
    if ref is None:
        return False
    for candidate in (
        getattr(ref, "resolved", None),
        getattr(ref, "cached_message", None),
    ):
        if isinstance(candidate, discord.Message) and getattr(candidate.author, "bot", False):
            return True
    return False


def _pisahkan_arg_dan_prompt(raw_arg: str) -> tuple[str, str]:
    """Memisahkan argumen utama dan `prompt: ...` opsional."""
    parts = PROMPT_SPLIT_RE.split(raw_arg, maxsplit=1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    return raw_arg.strip(), ""


async def _terapkan_efek_aksi(bot, canonical_cmd: str) -> None:
    session = getattr(bot, "session", None)
    apply_action = getattr(session, "apply_action", None)
    if callable(apply_action):
        result = apply_action(canonical_cmd)
        if inspect.isawaitable(result):
            await result
        return

    # Kompatibilitas sesi sederhana yang hanya punya adjust_affinity.
    delta = affinity_delta_for_action(canonical_cmd)
    if not delta:
        return
    adjust = getattr(session, "adjust_affinity", None)
    if not callable(adjust):
        return
    result = adjust(delta)
    if inspect.isawaitable(result):
        await result


async def handle_action_command(
    bot,
    message: discord.Message,
    cmd: str,
    arg: str,
    user_name: str,
    user_persona: str,
    is_targeted: bool,
    is_responder: bool,
) -> bool:
    canonical = ACTION_ALIASES.get(cmd, cmd)
    if canonical not in ACTION_DEFS:
        return False

    # Mention/reply banyak bot -> hanya responder (ID terkecil) yang mengeksekusi.
    if _has_explicit_bot_target(message) and not is_responder:
        return True

    if not is_targeted:
        if is_responder and not bot.is_any_character_triggered(message.content):
            contoh = f"{canonical} @nama cookies" if canonical == "!give" else f"{canonical} @nama"
            await message.reply(f"*Arahkan aksi ke karakter terlebih dahulu, contoh: `{contoh}`*")
        return True

    needs_arg, label_aksi, default_template = ACTION_DEFS[canonical]
    clean_arg = _bersihkan_target_dari_arg(bot, arg) if arg else ""
    item_arg, custom_prompt = _pisahkan_arg_dan_prompt(clean_arg)

    if needs_arg and not item_arg:
        await message.reply(
            f"*Sebutkan hadiahnya, contoh: `{cmd} @{bot.card['name']} cookies` "
            f"atau `{cmd} @{bot.card['name']} cookies prompt: sambil tersipu`*"
        )
        return True

    char_name = bot.card["name"]

    if custom_prompt:
        if canonical == "!give":
            aksi_teks = (
                f"{user_name} memberikan hadiah berupa '{item_arg}' kepada {char_name} "
                f"(arahan aksi: {custom_prompt})."
            )
        else:
            aksi_teks = (
                f"{user_name} melakukan aksi {label_aksi} kepada {char_name}: {custom_prompt}."
            )
    else:
        aksi_teks = default_template.format(user=user_name, char=char_name, arg=item_arg)

    prompt_text = (
        f"[INTERAKSI FISIK LANGSUNG DARI {user_name}: {aksi_teks} "
        f"Rasakan aksi/sentuhan tersebut secara langsung, lalu balas dengan reaksi fisik, ekspresi, "
        f"perasaan, dan dialog {char_name} yang natural sesuai kepribadiannya.]"
    )

    await _terapkan_efek_aksi(bot, canonical)
    await bot.kirim_dan_balas(message, prompt_text, user_name, user_persona, format_rp=True)
    return True
