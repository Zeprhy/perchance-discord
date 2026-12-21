"""Command !bicara / !ajak: karakter sumber bicara secara terarah ke target karakter lain."""
from __future__ import annotations

import re
import logging

logger = logging.getLogger(__name__)

MENTION_RE = re.compile(r"<@!?(\d+)>")


def _resolve_char(bot, coordinator, text_or_mention, exclude_char_id=None):
    """Resolusi karakter dari mention Discord atau nama. Mengembalikan bot atau None."""
    # Coba mention terlebih dahulu.
    m = MENTION_RE.search(text_or_mention)
    if m:
        try:
            user_id = int(m.group(1))
        except ValueError:
            user_id = None
        if user_id is not None:
            char_id = coordinator._user_to_char.get(user_id)
            if char_id and char_id != exclude_char_id:
                target = coordinator.get_bot(char_id)
                if target is not None:
                    return target
    # Fallback: cocokkan nama karakter secara eksak.
    name = (text_or_mention or "").strip()
    for char_id, candidate in coordinator._bots.items():
        if char_id == exclude_char_id:
            continue
        candidate_name = str(candidate.card.get("name") or "").strip()
        if candidate_name and candidate_name.lower() == name.lower():
            return candidate
    return None


async def handle_talkto_command(
    bot, message, cmd: str, arg: str, user_name: str, user_persona: str,
    is_targeted: bool, is_responder: bool,
) -> bool:
    """User menyuruh karakter sumber bicara secara terarah ke target karakter lain.

    Contoh: ``!bicara @Rena ke @Seika`` atau ``!bicara Rena ke Seika``.
    Jika sumber tidak ditentukan, bot yang menerima perintah digunakan sebagai sumber.
    """
    coordinator = getattr(bot, "group", None)
    if coordinator is None:
        return True

    raw = (arg or "").strip()
    if not raw:
        await message.reply(
            "*Contoh penggunaan: `!bicara @Rena ke @Seika` atau `!bicara Rena ke Seika`*"
        )
        return True

    # Format yang didukung: "sumber ke target", "ke target", atau hanya "target".
    # Jika sumber tidak disebut, bot penerima perintah digunakan sebagai sumber.
    source = bot
    target_text = raw

    m = re.match(r"^(?P<source>.+?)\s+ke\s+(?P<target>.+)$", raw, flags=re.IGNORECASE)
    if m:
        source_text = m.group("source").strip()
        candidate_target = m.group("target").strip()
        resolved_source = _resolve_char(bot, coordinator, source_text)
        if resolved_source is not None:
            source = resolved_source
            target_text = candidate_target
        # Jika source_text bukan karakter yang dikenal, biarkan target_text = raw
        # (mungkin nama target yang mengandung kata "ke").
    elif re.match(r"^ke\s+", raw, flags=re.IGNORECASE):
        target_text = re.sub(r"^ke\s+", "", raw, flags=re.IGNORECASE).strip()

    if not target_text:
        await message.reply(
            "*Sebutkan target, contoh: `!bicara @Rena ke @Seika`*"
        )
        return True

    resolved_target = _resolve_char(
        bot, coordinator, target_text, exclude_char_id=source.char_id
    )
    if resolved_target is None:
        await message.reply(
            f"*Karakter target '{target_text}' tidak ditemukan.*"
        )
        return True

    target_name = str(resolved_target.card.get("name") or resolved_target.char_id)
    source_name = str(source.card.get("name") or source.char_id)

    prompt_text = (
        f"[INTERAKSI KARAKTER: {source_name} sedang bicara secara langsung dengan "
        f"{target_name} di adegan yang sama. Bicara sebagai {source_name}, ajak topik, "
        f"tawarkan reaksi, atau lanjutkan percakapan dengan {target_name}. "
        f"Jangan menulis dialog/aksi untuk {target_name}.]"
    )

    await source.kirim_dan_balas(
        message,
        prompt_text,
        user_name,
        user_persona,
        format_rp=True,
        group_depth=1,
        group_visited=frozenset({source.char_id}),
        notify_group=True,
    )
    return True
