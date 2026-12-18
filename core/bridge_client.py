from __future__ import annotations

import base64
from typing import Any, Optional

import httpx

from core.config import MAX_MEMORY_CHARS


class PerchanceBridgeClient:
    """HTTP client tipis untuk server bridge perchance-chat-api lokal."""

    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        timeout: float = 300.0,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        kwargs: dict[str, Any] = {}
        if transport is not None:
            kwargs["transport"] = transport
        self.client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers=headers,
            timeout=httpx.Timeout(timeout, connect=10.0),
            **kwargs,
        )

    async def health(self) -> Optional[dict[str, Any]]:
        try:
            res = await self.client.get("/v1/health", timeout=5.0)
            if res.status_code == 200:
                data = res.json()
                return data if isinstance(data, dict) else None
        except httpx.HTTPError:
            return None
        return None

    async def buat_karakter(self, payload: dict[str, Any]) -> str:
        res = await self.client.post("/v1/characters", json=payload)
        res.raise_for_status()
        return res.json()["id"]

    async def patch_karakter(self, remote_char_id: str, payload: dict[str, Any]) -> None:
        res = await self.client.patch(f"/v1/characters/{remote_char_id}", json=payload)
        res.raise_for_status()

    async def hapus_karakter(self, remote_char_id: str) -> None:
        res = await self.client.delete(f"/v1/characters/{remote_char_id}")
        if res.status_code != 404:
            res.raise_for_status()

    async def tambah_lore(self, remote_char_id: str, lore_items: list[dict[str, Any]]) -> None:
        for item in lore_items:
            res = await self.client.post(
                f"/v1/characters/{remote_char_id}/lore",
                json={
                    "keys": item["keys"],
                    "content": item["content"],
                    "position": item.get("position", "before"),
                },
            )
            res.raise_for_status()

    async def ambil_lore(self, remote_char_id: str) -> list[dict[str, Any]]:
        res = await self.client.get(f"/v1/characters/{remote_char_id}/lore")
        res.raise_for_status()
        data = res.json()
        return data if isinstance(data, list) else []

    async def hapus_lore(self, lore_id: str) -> None:
        res = await self.client.delete(f"/v1/lore/{lore_id}")
        if res.status_code != 404:
            res.raise_for_status()

    async def buat_chat(
        self,
        remote_char_id: str,
        title: str,
        user_name: str,
        settings: Optional[dict[str, Any]] = None,
    ) -> str:
        payload: dict[str, Any] = {
            "title": title,
            "character_ids": [remote_char_id],
            "user_name": user_name,
        }
        if settings is not None:
            payload["settings"] = settings
        res = await self.client.post("/v1/chats", json=payload)
        res.raise_for_status()
        return res.json()["id"]

    async def patch_chat(self, chat_id: str, payload: dict[str, Any]) -> None:
        res = await self.client.patch(f"/v1/chats/{chat_id}", json=payload)
        res.raise_for_status()

    async def kirim_pesan(self, chat_id: str, user_name: str, teks_user: str) -> None:
        res = await self.client.post(
            f"/v1/chats/{chat_id}/messages",
            json={"role": "user", "name": user_name, "content": teks_user},
        )
        res.raise_for_status()

    async def generate_balasan(self, chat_id: str, char_name: str) -> str:
        gen_res = await self.client.post(
            f"/v1/chats/{chat_id}/generate",
            json={"num_messages": 1, "speaker": char_name},
        )
        gen_res.raise_for_status()
        data = gen_res.json()

        if isinstance(data, dict):
            messages = data.get("messages")
            if isinstance(messages, list) and messages:
                last_msg = messages[-1]
                if isinstance(last_msg, dict):
                    return (last_msg.get("content") or last_msg.get("text") or "").strip()
            for key in ("reply", "text", "content", "raw_text"):
                value = data.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()

        return str(data).strip()

    async def kirim_pesan_dan_generate(
        self, chat_id: str, char_name: str, user_name: str, teks_user: str
    ) -> str:
        await self.kirim_pesan(chat_id, user_name, teks_user)
        return await self.generate_balasan(chat_id, char_name)

    async def hapus_chat(self, chat_id: str) -> None:
        res = await self.client.delete(f"/v1/chats/{chat_id}")
        if res.status_code != 404:
            res.raise_for_status()

    async def ambil_memori(self, chat_id: str) -> str:
        try:
            res = await self.client.get(f"/v1/chats/{chat_id}")
            if res.status_code == 200:
                data = res.json()
                if isinstance(data, dict):
                    return (data.get("memory") or "").strip()
        except httpx.HTTPError:
            pass
        return ""

    async def ambil_pesan_terakhir(self, chat_id: str, limit: int = 6) -> list[dict[str, Any]]:
        try:
            res = await self.client.get(
                f"/v1/chats/{chat_id}/messages", params={"limit": limit}
            )
            if res.status_code == 200:
                data = res.json()
                msgs = data if isinstance(data, list) else data.get("messages", [])
                if isinstance(msgs, list):
                    return msgs[-limit:]
        except httpx.HTTPError:
            pass
        return []

    async def ambil_dan_ringkas_memori(self, chat_id: str) -> str:
        try:
            res = await self.client.post(f"/v1/chats/{chat_id}/memory/summarize", json={})
            res.raise_for_status()
        except httpx.HTTPError:
            pass
        return await self.ambil_memori(chat_id)

    async def simpan_memori(self, chat_id: str, memory_text: str) -> None:
        text = (memory_text or "").strip()
        if not text:
            return
        if len(text) > MAX_MEMORY_CHARS:
            text = text[-MAX_MEMORY_CHARS:]

        # PATCH /v1/chats/{id} menerima JSON body (ChatPatch.memory), bukan query param.
        await self.patch_chat(chat_id, {"memory": text})

    async def simpan_pengaturan_chat(self, chat_id: str, settings: dict[str, Any]) -> None:
        await self.patch_chat(chat_id, {"settings": settings})

    async def generate_image(self, chat_id: Optional[str], prompt: str) -> tuple[Optional[bytes], Optional[str]]:
        base_payload: dict[str, Any] = {
            "prompt": prompt,
            "shape": "square",
            "resolution": "768x768",
        }

        if chat_id:
            # as_message=False penting: gambar tidak boleh mengotori history RP.
            chat_payload = {**base_payload, "as_message": False}
            res = await self.client.post(f"/v1/chats/{chat_id}/images", json=chat_payload)
            if res.status_code == 404:
                res = await self.client.post("/v1/images", json=base_payload)
        else:
            res = await self.client.post("/v1/images", json=base_payload)

        res.raise_for_status()
        data = res.json()

        img_obj = data.get("image") if isinstance(data.get("image"), dict) else data
        data_url = img_obj.get("data_url") or data.get("data_url")
        if isinstance(data_url, str) and data_url.startswith("data:") and "," in data_url:
            return base64.b64decode(data_url.split(",", 1)[1]), None

        img_id = img_obj.get("id") or data.get("image_id")
        if img_id:
            dl = await self.client.get(f"/v1/images/{img_id}/download")
            if dl.status_code == 200:
                return dl.content, None

        return None, img_obj.get("url") or data.get("url")

    async def tutup(self) -> None:
        await self.client.aclose()
