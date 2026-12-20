"""Perintah QOL: relationship/affinity, schedule/calendar, dan bahasa."""
from __future__ import annotations

from typing import Any

from core.rpg_state import (
    affinity_label,
    affinity_milestone_hint,
    format_affinity,
)

SPECIAL_SCENES: dict[str, str] = {
    "Dekat": (
        "Scene khusus terbuka: kencan berdua di tempat favorit, cerita rahasia, "
        "dan momen mesra eksklusif."
    ),
}


def _session_of(bot: Any) -> Any:
    return getattr(bot, "session", None)


def _relationship_matrix(bot: Any) -> list[str]:
    group = getattr(bot, "group", None)
    if group is None:
        return []
    registered_fn = getattr(group, "registered_characters", None)
    if not callable(registered_fn):
        return []
    try:
        registered = registered_fn() or {}
    except Exception:
        return []
    get_bot = getattr(group, "get_bot", None)
    lines: list[str] = []
    for char_id, name in registered.items():
        other_bot = get_bot(char_id) if callable(get_bot) else None
        session = _session_of(other_bot)
        score = getattr(session, "affinity", None)
        if score is None:
            continue
        lines.append(f"- **{name}**: {format_affinity(score)}")
    return lines


def _format_relationship(bot: Any, user_name: str) -> str:
    session = _session_of(bot)
    char_name = (getattr(bot, "card", {}) or {}).get("name") or "Karakter"
    if session is None:
        return "*Karakter belum siap; kirim pesan biasa dulu.*"
    score = getattr(session, "affinity", 0)
    lines = [
        f"**Affinity {char_name} terhadap {user_name or 'User'}:** {format_affinity(score)}",
        f"**Sikap:** {affinity_milestone_hint(score)}",
    ]
    matrix = _relationship_matrix(bot)
    if matrix:
        lines.append("\n**Matriks Hubungan:**")
        lines.extend(matrix)
    lines.append("\nUbah: `!relationship +10` / `-5` / `65`")
    return "\n".join(lines)


async def handle_relationship_command(
    bot: Any,
    message: Any,
    arg: str,
    user_name: str,
    user_persona: str,
) -> None:
    session = _session_of(bot)
    if session is None:
        await message.reply("*Karakter belum siap; kirim pesan biasa dulu.*")
        return

    text = (arg or "").strip()
    if not text:
        await message.reply(_format_relationship(bot, user_name))
        return

    old_score = getattr(session, "affinity", 0)
    adjust = getattr(session, "adjust_affinity", None)
    if not callable(adjust):
        await message.reply("*Session tidak mendukung perubahan affinity.*")
        return

    try:
        if text[0] in "+-" and text[1:].strip().lstrip("+-").isdigit():
            delta = int(text)
        elif text.isdigit() or (text.startswith("-") and text[1:].isdigit()):
            delta = int(text) - int(old_score)
        else:
            raise ValueError(text)
    except ValueError:
        await message.reply(
            "*Format: `!relationship` (lihat), `!relationship +10`, `!relationship -5`, "
            "atau `!relationship 65`.*"
        )
        return

    new_score = adjust(delta)
    old_label = affinity_label(old_score)
    new_label = affinity_label(new_score)
    char_name = (getattr(bot, "card", {}) or {}).get("name") or "Karakter"
    lines = [
        f"**Affinity {char_name} terhadap {user_name or 'User'}:** "
        f"{format_affinity(new_score)}",
        f"**Sikap:** {affinity_milestone_hint(new_score)}",
    ]
    if new_label != old_label and new_label in SPECIAL_SCENES:
        lines.append(f"\n🎉 {SPECIAL_SCENES[new_label]}")
    await message.reply("\n".join(lines))
