from __future__ import annotations

import asyncio
import logging
from typing import Optional

import httpx

from core.bridge_client import PerchanceBridgeClient

logger = logging.getLogger(__name__)

PAINTER_PAYLOAD = {
    "name": "ScenePainter",
    "description": "Expert visual scene prompt writer for anime illustrations.",
    "instruction": (
        "Convert the given roleplay moment into ONE concise English image-generation prompt "
        "(50-90 words). MUST include: character appearance & outfit, facial expression, "
        "current pose/action, exact location/setting, time of day, lighting, and atmosphere. "
        "Output ONLY the visual prompt text, no quotes, no explanation."
    ),
    "reminder": "Output ONLY the English visual prompt.",
    "greeting": "",
    "strict_rules": ["Output only one English image prompt."],
}


class ScenePainter:
    """Mengubah konteks RP menjadi prompt visual lewat karakter bridge sementara."""

    def __init__(self, bridge: PerchanceBridgeClient) -> None:
        self.bridge = bridge
        self._char_id: Optional[str] = None
        self._lock = asyncio.Lock()

    async def _ensure_painter_char(self) -> str:
        if self._char_id:
            return self._char_id
        self._char_id = await self.bridge.buat_karakter(PAINTER_PAYLOAD)
        return self._char_id

    async def prompt_from_context(self, context_text: str) -> str:
        async with self._lock:
            char_id = await self._ensure_painter_char()
            try:
                chat_id = await self.bridge.buat_chat(char_id, "ScenePainterTemp", "Director")
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code != 404:
                    raise
                self._char_id = None
                char_id = await self._ensure_painter_char()
                chat_id = await self.bridge.buat_chat(char_id, "ScenePainterTemp", "Director")

            try:
                prompt = await self.bridge.kirim_pesan_dan_generate(
                    chat_id=chat_id,
                    char_name="ScenePainter",
                    user_name="Director",
                    teks_user=context_text,
                )
                return prompt.strip().strip('"')
            finally:
                try:
                    await self.bridge.hapus_chat(chat_id)
                except httpx.HTTPError:
                    pass

    async def tutup(self) -> None:
        if not self._char_id:
            return
        try:
            await self.bridge.hapus_karakter(self._char_id)
        except httpx.HTTPError:
            pass
        self._char_id = None
