from __future__ import annotations

import asyncio
import base64
import json
from typing import Any, Awaitable, Callable, Optional, TypeVar

import httpx

from core.config import MAX_MEMORY_CHARS

T = TypeVar("T")

TRANSIENT_HTTP_STATUSES = {502, 503, 504}
TRANSIENT_MAX_RETRIES = 2
TRANSIENT_RETRY_DELAY_SECONDS = 2.0


class BridgeGenerationError(RuntimeError):
    """Error generasi yang dikirim lewat event SSE dari /generate/stream."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


def is_transient_bridge_error(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in TRANSIENT_HTTP_STATUSES
    if isinstance(exc, BridgeGenerationError):
        return exc.status_code in TRANSIENT_HTTP_STATUSES
    return isinstance(exc, (httpx.TimeoutException, httpx.ConnectError))


async def retry_transient(
    operation: Callable[[], Awaitable[T]],
    *,
    max_retries: int = TRANSIENT_MAX_RETRIES,
    delay: float = TRANSIENT_RETRY_DELAY_SECONDS,
) -> T:
    """Ulangi operasi untuk error sementara (502/503/504, timeout, connect)."""
    attempt = 0
    while True:
        try:
            return await operation()
        except Exception as exc:
            if not is_transient_bridge_error(exc) or attempt >= max_retries:
                raise
            attempt += 1
            await asyncio.sleep(delay)


class PerchanceBridgeClient:
    """HTTP client tipis untuk server bridge perchance-chat-api lokal."""

    # Menandakan retry transient sudah ditangani di level client.
    handles_transient_retry = True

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
        # Queue global per client: semua generate teks & gambar berurutan.
        self._queue_lock = asyncio.Lock()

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

    async def daftar_karakter(self) -> list[dict[str, Any]]:
        res = await self.client.get("/v1/characters")
        res.raise_for_status()
        data = res.json()
        return data if isinstance(data, list) else []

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
        include_greetings: bool = True,
    ) -> str:
        payload: dict[str, Any] = {
            "title": title,
            "character_ids": [remote_char_id],
            "user_name": user_name,
        }
        if settings is not None:
            payload["settings"] = settings
        if not include_greetings:
            payload["include_greetings"] = False
        res = await self.client.post("/v1/chats", json=payload)
        res.raise_for_status()
        return res.json()["id"]

    async def daftar_chat(self) -> list[dict[str, Any]]:
        res = await self.client.get("/v1/chats")
        res.raise_for_status()
        data = res.json()
        return data if isinstance(data, list) else []

    async def ambil_chat(self, chat_id: str) -> Optional[dict[str, Any]]:
        res = await self.client.get(f"/v1/chats/{chat_id}")
        res.raise_for_status()
        data = res.json()
        return data if isinstance(data, dict) else None

    async def daftar_pesan(self, chat_id: str, limit: int = 200) -> list[dict[str, Any]]:
        res = await self.client.get(
            f"/v1/chats/{chat_id}/messages", params={"limit": limit}
        )
        res.raise_for_status()
        data = res.json()
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            messages = data.get("messages")
            return messages if isinstance(messages, list) else []
        return []

    async def kirim_pesan_mentah(
        self,
        chat_id: str,
        role: str,
        content: str,
        speaker: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        payload: dict[str, Any] = {"role": role, "content": content}
        if speaker:
            payload["speaker"] = speaker
        async with self._queue_lock:
            res = await self.client.post(f"/v1/chats/{chat_id}/messages", json=payload)
            res.raise_for_status()
        try:
            data = res.json()
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    async def patch_chat(self, chat_id: str, payload: dict[str, Any]) -> None:
        res = await self.client.patch(f"/v1/chats/{chat_id}", json=payload)
        res.raise_for_status()

    async def kirim_pesan(self, chat_id: str, user_name: str, teks_user: str) -> None:
        # Jangan retry POST /messages di sini agar pesan user tidak dobel.
        async with self._queue_lock:
            res = await self.client.post(
                f"/v1/chats/{chat_id}/messages",
                json={"role": "user", "name": user_name, "content": teks_user},
            )
            res.raise_for_status()

    @staticmethod
    def _generate_payload(char_name: str, extra_instruction: str = "") -> dict[str, Any]:
        payload: dict[str, Any] = {"num_messages": 1, "speaker": char_name}
        if extra_instruction.strip():
            payload["extra_instruction"] = extra_instruction.strip()
        return payload

    @staticmethod
    def _extract_reply(data: Any) -> str:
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

    async def generate_balasan(
        self, chat_id: str, char_name: str, extra_instruction: str = ""
    ) -> str:
        payload = self._generate_payload(char_name, extra_instruction)

        async def _once() -> str:
            gen_res = await self.client.post(
                f"/v1/chats/{chat_id}/generate", json=payload
            )
            gen_res.raise_for_status()
            return self._extract_reply(gen_res.json())

        # Lock hanya di transaksi terluar; retry hanya mengulang POST /generate.
        async with self._queue_lock:
            return await retry_transient(_once)

    async def generate_balasan_stream(
        self,
        chat_id: str,
        char_name: str,
        extra_instruction: str = "",
        on_token: Optional[Callable[[str], Awaitable[None]]] = None,
    ) -> str:
        """Stream balasan via SSE /generate/stream, panggil on_token tiap chunk."""
        payload = self._generate_payload(char_name, extra_instruction)
        async with self._queue_lock:
            return await self._stream_with_retry(
                chat_id, payload, on_token
            )

    async def _stream_with_retry(
        self,
        chat_id: str,
        payload: dict[str, Any],
        on_token: Optional[Callable[[str], Awaitable[None]]] = None,
    ) -> str:
        attempt = 0
        while True:
            tokens: list[str] = []
            final_text = ""
            emitted = False
            try:
                async with self.client.stream(
                    "POST", f"/v1/chats/{chat_id}/generate/stream", json=payload
                ) as res:
                    res.raise_for_status()
                    async for raw_line in res.aiter_lines():
                        line = raw_line.strip()
                        if not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        if not raw:
                            continue
                        try:
                            event = json.loads(raw)
                        except ValueError:
                            continue
                        if not isinstance(event, dict):
                            continue
                        event_type = event.get("type")
                        if event_type == "token":
                            text = event.get("text")
                            if isinstance(text, str) and text:
                                tokens.append(text)
                                emitted = True
                                if on_token is not None:
                                    await on_token(text)
                        elif event_type == "done":
                            messages = event.get("messages")
                            if isinstance(messages, list) and messages:
                                last = messages[-1]
                                if isinstance(last, dict):
                                    final_text = (
                                        last.get("content") or last.get("text") or ""
                                    ).strip()
                            if not final_text:
                                raw_text = event.get("raw_text")
                                if isinstance(raw_text, str):
                                    final_text = raw_text.strip()
                        elif event_type == "error":
                            detail = str(event.get("detail") or "stream generation error")
                            code = str(event.get("code") or "")
                            status = (
                                429
                                if code
                                in {
                                    "invalid_data",
                                    "network_busy",
                                    "too_many_requests",
                                    "rate_limited",
                                }
                                else 502
                            )
                            raise BridgeGenerationError(detail, status)

                return final_text or "".join(tokens).strip()
            except Exception as exc:
                # Jangan ulang stream yang sudah mengirim token agar preview tidak dobel.
                if (
                    emitted
                    or not is_transient_bridge_error(exc)
                    or attempt >= TRANSIENT_MAX_RETRIES
                ):
                    raise
                attempt += 1
                await asyncio.sleep(TRANSIENT_RETRY_DELAY_SECONDS)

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
            messages = await self.daftar_pesan(chat_id, limit=limit)
            return messages[-limit:]
        except httpx.HTTPError:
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

        async def _once() -> tuple[Optional[bytes], Optional[str]]:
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

        # Lock di transaksi terluar; retry hanya mengulang request gambar.
        async with self._queue_lock:
            return await retry_transient(_once)

    async def tutup(self) -> None:
        await self.client.aclose()
