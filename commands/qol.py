"""Perintah QOL: relationship/affinity, schedule/calendar, dan bahasa."""
from __future__ import annotations

from typing import Any

from core.rpg_state import (
    affinity_label,
    affinity_milestone_hint,
    format_affinity,
)
from core.runtime_settings import (
    LANGUAGE_ALIASES,
    LANGUAGE_LABELS,
    LANGUAGES,
    get_language,
    normalize_language,
    set_language,
)
from core.schedule import (
    ScheduleEvent,
    add_event,
    apply_event_to_world,
    list_events,
    remove_event,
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


def _save_session(session: Any) -> None:
    save = getattr(session, "_save", None)
    if callable(save):
        try:
            save()
        except Exception:
            pass


def _format_schedule(events: list[ScheduleEvent]) -> str:
    if not events:
        return "*Belum ada jadwal/event.* Tambah: `!schedule add <judul> | <waktu> | <lokasi> | <suasana>`"
    lines = ["**Jadwal & Event:**"]
    for index, event in enumerate(events, start=1):
        details = [part for part in (event.time_of_day, event.location, event.atmosphere) if part]
        suffix = f" — {' · '.join(details)}" if details else ""
        recurring = f" ({event.recurring})" if event.recurring else ""
        lines.append(f"{index}. **{event.title}**{suffix}{recurring}")
    lines.append("\nTerapkan: `!schedule apply <nomor>` · Hapus: `!schedule remove <nomor>`")
    return "\n".join(lines)


async def handle_schedule_command(
    bot: Any,
    message: Any,
    arg: str,
    user_name: str,
    user_persona: str,
) -> None:
    session = _session_of(bot)
    state = getattr(session, "state", None)
    if session is None or not isinstance(state, dict):
        await message.reply("*Karakter belum siap; kirim pesan biasa dulu.*")
        return

    text = (arg or "").strip()
    lower = text.lower()
    if not text or lower in {"list", "lihat", "calendar"}:
        await message.reply(_format_schedule(list_events(state)))
        return

    if lower.startswith("add "):
        raw = text[4:].strip()
        parts = [part.strip() for part in raw.split("|")]
        title = parts[0] if parts else ""
        if not title:
            await message.reply(
                "*Format: `!schedule add <judul> | <waktu> | <lokasi> | <suasana>`*"
            )
            return
        event = ScheduleEvent(
            title=title,
            time_of_day=parts[1] if len(parts) > 1 else "",
            location=parts[2] if len(parts) > 2 else "",
            atmosphere=parts[3] if len(parts) > 3 else "",
            recurring=parts[4] if len(parts) > 4 else "",
        )
        try:
            events = add_event(state, event)
        except ValueError as exc:
            await message.reply(f"*{exc}*")
            return
        _save_session(session)
        await message.reply(
            f"✅ Event jadwal ditambahkan: **{event.title}** "
            f"(total {len(events)} event)."
        )
        return

    if lower.startswith("apply ") or lower.startswith("terapkan "):
        raw_index = text.split(None, 1)[1].strip() if " " in text else ""
        events = list_events(state)
        try:
            index = int(raw_index)
        except ValueError:
            index = 0
        if index < 1 or index > len(events):
            await message.reply(
                f"*Nomor event tidak valid. Pilih 1-{len(events) if events else 0}.*"
            )
            return
        event = events[index - 1]
        fields = apply_event_to_world(state, event)
        setter = getattr(session, "set_world_state", None)
        if callable(setter):
            setter(**fields)
        else:
            world = state.get("world_state")
            if not isinstance(world, dict):
                world = {}
                state["world_state"] = world
            world.update(fields)
            _save_session(session)
        detail = ", ".join(f"{key}={value}" for key, value in fields.items()) or "tidak ada field"
        await message.reply(f"✅ Event **{event.title}** diterapkan ke world_state ({detail}).")
        return

    if lower.startswith("remove ") or lower.startswith("hapus "):
        raw_index = text.split(None, 1)[1].strip() if " " in text else ""
        try:
            index = int(raw_index)
        except ValueError:
            index = 0
        removed = remove_event(state, index - 1)
        if removed is None:
            await message.reply("*Nomor event tidak valid.*")
            return
        _save_session(session)
        await message.reply(f"🗑️ Event **{removed.title}** dihapus dari jadwal.")
        return

    await message.reply(
        "*Format: `!schedule` / `!schedule list`, `!schedule add <judul> | <waktu> | "
        "<lokasi> | <suasana>`, `!schedule apply <nomor>`, `!schedule remove <nomor>`.*"
    )


async def handle_lang_command(
    bot: Any,
    message: Any,
    arg: str,
    user_name: str,
    user_persona: str,
) -> None:
    current = get_language()
    raw = " ".join((arg or "").strip().lower().split())
    if not raw:
        await message.reply(
            f"**Bahasa balasan aktif:** {LANGUAGE_LABELS[current]} (`{current}`)\n"
            "Ubah: `!lang id` / `!lang en` / `!lang jp` "
            "(alias: `indonesia`, `english`, `japanese`)."
        )
        return
    if raw not in LANGUAGES and raw not in LANGUAGE_ALIASES:
        await message.reply(
            "*Bahasa tidak dikenal. Pilih: `id` (Indonesia), `en` (English), "
            "atau `jp` (日本語).*"
        )
        return
    normalized = set_language(normalize_language(raw))
    await message.reply(
        f"✅ Bahasa balasan diubah ke **{LANGUAGE_LABELS[normalized]}** (`{normalized}`)."
    )


async def handle_event_command(
    bot: Any,
    message: Any,
    arg: str,
    user_name: str,
    user_persona: str,
) -> None:
    """Tampilkan, tambah, atau memicu event adegan bersama per channel.

    - Tanpa argumen / `list` / `lihat`: tampilkan konteks scene saat ini.
    - `random` / `acak`: memicu event adegan acak lalu minta reaksi karakter.
    - Lainnya: tambah event manual dengan deskripsi yang diberikan.
    """
    group = getattr(bot, "group", None)
    scene_fn = getattr(group, "scene_context", None) if group is not None else None
    push_fn = getattr(group, "push_scene_event", None) if group is not None else None
    trigger_fn = (
        getattr(group, "trigger_random_scene_event", None)
        if group is not None
        else None
    )

    if group is None or scene_fn is None:
        await message.reply("*Adegan belum tersedia.*")
        return

    text = (arg or "").strip()
    lower = text.lower()

    if not text or lower in {"list", "lihat", "tampilkan"}:
        context = ""
        try:
            context = scene_fn(message.channel) or ""
        except Exception:
            context = ""
        if context:
            await message.reply(context)
        else:
            await message.reply("*Belum ada event adegan.*")
        return

    if lower in {"random", "acak"}:
        if trigger_fn is None:
            await message.reply("*Event adegan acak tidak tersedia.*")
            return
        try:
            event = trigger_fn(message.channel)
        except Exception:
            event = None
        if event is None:
            await message.reply("*Gagal memicu event adegan acak.*")
            return
        await bot.kirim_dan_balas(
            message,
            f"[EVENT ADEGAN: {event.description}. Reaksi natural sebagai karakter pada event ini.]",
            user_name,
            user_persona,
        )
        return

    if not text:
        await message.reply("*Deskripsi event tidak boleh kosong.*")
        return
    if push_fn is None:
        await message.reply("*Event adegan tidak tersedia.*")
        return
    event = push_fn(message.channel, text, kind="manual")
    if event is None:
        await message.reply("*Deskripsi event tidak valid.*")
        return
    await bot.kirim_dan_balas(
        message,
        f"[EVENT ADEGAN: {event.description}. Reaksi natural sebagai karakter pada event ini.]",
        user_name,
        user_persona,
    )
