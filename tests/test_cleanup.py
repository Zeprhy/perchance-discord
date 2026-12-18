import json
from datetime import datetime, timezone

import httpx

from core.cleanup import cleanup_orphan_remotes


class CleanupBridge:
    def __init__(self, characters=None, chats=None):
        self.characters = list(characters or [])
        self.chats = list(chats or [])
        self.deleted_chats = []
        self.deleted_chars = []
        self.fail_list = False

    async def daftar_karakter(self):
        if self.fail_list:
            raise httpx.ConnectError("bridge off")
        return [dict(c) for c in self.characters]

    async def daftar_chat(self):
        if self.fail_list:
            raise httpx.ConnectError("bridge off")
        return [dict(c) for c in self.chats]

    async def hapus_chat(self, chat_id):
        self.deleted_chats.append(chat_id)

    async def hapus_karakter(self, char_id):
        self.deleted_chars.append(char_id)


def _write_state(history_dir, filename, char_id=None, chat_id=None):
    payload = {}
    if char_id:
        payload["remote_char_id"] = char_id
    if chat_id:
        payload["chat_id"] = chat_id
    (history_dir / filename).write_text(json.dumps(payload), encoding="utf-8")


async def test_cleanup_menghapus_orphan_lokal_dan_mempertahankan_referensi(tmp_path):
    history = tmp_path / "history"
    history.mkdir()
    _write_state(history, "seika_state.json", "char_keep", "chat_keep")

    old = "2026-12-18T09:00:00+00:00"
    recent = "2026-12-18T11:59:30+00:00"
    bridge = CleanupBridge(
        characters=[
            {"id": "char_keep", "created_at": old},
            {"id": "char_orphan", "created_at": old},
            {"id": "char_recent", "created_at": recent},
            {"id": "char_foreign", "created_at": old},
            {"id": "char_painter", "created_at": old},
        ],
        chats=[
            {
                "id": "chat_keep",
                "title": "Discord-Seika",
                "character_ids": ["char_keep"],
                "created_at": old,
            },
            {
                "id": "chat_orphan",
                "title": "Discord-Seika",
                "character_ids": ["char_orphan"],
                "created_at": old,
            },
            {
                "id": "chat_recent",
                "title": "Discord-Seika",
                "character_ids": ["char_recent"],
                "created_at": recent,
            },
            {
                "id": "chat_foreign",
                "title": "Catatan Pribadi",
                "character_ids": ["char_foreign"],
                "created_at": old,
            },
            {
                "id": "chat_painter",
                "title": "ScenePainterTemp",
                "character_ids": ["char_painter"],
                "created_at": old,
            },
        ],
    )
    now = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)

    result = await cleanup_orphan_remotes(
        bridge, history, grace_seconds=60, now=now
    )

    assert set(result["chats"]) == {"chat_orphan", "chat_painter"}
    assert set(result["characters"]) == {"char_orphan", "char_painter"}
    assert "chat_keep" not in bridge.deleted_chats
    assert "chat_foreign" not in bridge.deleted_chats
    assert "chat_recent" not in bridge.deleted_chats
    assert "char_keep" not in bridge.deleted_chars
    assert "char_foreign" not in bridge.deleted_chars
    assert "char_recent" not in bridge.deleted_chars


async def test_cleanup_mempertahankan_karakter_dari_chat_asing(tmp_path):
    history = tmp_path / "history"
    history.mkdir()
    old = "2026-12-18T09:00:00+00:00"
    bridge = CleanupBridge(
        characters=[{"id": "char_foreign", "created_at": old}],
        chats=[
            {
                "id": "chat_foreign",
                "title": "My Notes",
                "character_ids": ["char_foreign"],
                "created_at": old,
            }
        ],
    )
    result = await cleanup_orphan_remotes(
        bridge,
        history,
        grace_seconds=60,
        now=datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc),
    )

    assert result == {"chats": [], "characters": []}
    assert bridge.deleted_chars == []


async def test_cleanup_saat_bridge_error_tidak_menghapus_apa_pun(tmp_path):
    history = tmp_path / "history"
    history.mkdir()
    bridge = CleanupBridge()
    bridge.fail_list = True

    result = await cleanup_orphan_remotes(bridge, history)

    assert result == {"chats": [], "characters": []}
