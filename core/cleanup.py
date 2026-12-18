from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import httpx

from core.config import CHAT_TITLE_PREFIX

logger = logging.getLogger(__name__)

PAINTER_CHAT_TITLE_PREFIX = "ScenePainterTemp"


def _parse_timestamp(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _is_recent(item: dict[str, Any], now: datetime, grace_seconds: int) -> bool:
    if grace_seconds <= 0:
        return False
    created = _parse_timestamp(item.get("created_at"))
    if created is None:
        return False
    return (now - created).total_seconds() < grace_seconds


def collect_referenced_remote_ids(history_dir: Path) -> tuple[set[str], set[str]]:
    referenced_chars: set[str] = set()
    referenced_chats: set[str] = set()
    if not history_dir.is_dir():
        return referenced_chars, referenced_chats

    for path in sorted(history_dir.glob("*_state.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("[CLEANUP] State %s tidak bisa dibaca, skip.", path.name)
            continue
        if not isinstance(data, dict):
            continue
        char_id = data.get("remote_char_id")
        chat_id = data.get("chat_id")
        if isinstance(char_id, str) and char_id:
            referenced_chars.add(char_id)
        if isinstance(chat_id, str) and chat_id:
            referenced_chats.add(chat_id)
    return referenced_chars, referenced_chats


async def cleanup_orphan_remotes(
    bridge: Any,
    history_dir: Path,
    *,
    grace_seconds: int = 60,
    now: Optional[datetime] = None,
) -> dict[str, list[str]]:
    """Hapus karakter/chat remote yang tidak lagi direferensikan state lokal."""
    referenced_chars, referenced_chats = collect_referenced_remote_ids(history_dir)
    result: dict[str, list[str]] = {"chats": [], "characters": []}

    try:
        characters = await bridge.daftar_karakter()
        chats = await bridge.daftar_chat()
    except httpx.HTTPError as exc:
        logger.warning("[CLEANUP] Gagal mengambil daftar remote: %s", exc)
        return result

    current = now or datetime.now(timezone.utc)
    kept_chat_chars: set[str] = set()

    for chat in chats:
        chat_id = chat.get("id")
        if not isinstance(chat_id, str) or not chat_id:
            continue
        char_ids = [c for c in (chat.get("character_ids") or []) if isinstance(c, str)]
        if chat_id in referenced_chats:
            kept_chat_chars.update(char_ids)
            continue

        title = str(chat.get("title") or "")
        is_ours = (
            title.startswith(CHAT_TITLE_PREFIX)
            or title.startswith(PAINTER_CHAT_TITLE_PREFIX)
            or any(cid in referenced_chars for cid in char_ids)
        )
        if not is_ours:
            kept_chat_chars.update(char_ids)
            continue
        if _is_recent(chat, current, grace_seconds):
            kept_chat_chars.update(char_ids)
            continue

        try:
            await bridge.hapus_chat(chat_id)
            result["chats"].append(chat_id)
        except httpx.HTTPError as exc:
            logger.warning("[CLEANUP] Gagal hapus chat orphan %s: %s", chat_id, exc)
            kept_chat_chars.update(char_ids)

    keep_chars = referenced_chars | kept_chat_chars
    for character in characters:
        char_id = character.get("id")
        if not isinstance(char_id, str) or not char_id:
            continue
        if char_id in keep_chars:
            continue
        if _is_recent(character, current, grace_seconds):
            continue
        try:
            await bridge.hapus_karakter(char_id)
            result["characters"].append(char_id)
        except httpx.HTTPError as exc:
            logger.warning("[CLEANUP] Gagal hapus karakter orphan %s: %s", char_id, exc)

    return result
