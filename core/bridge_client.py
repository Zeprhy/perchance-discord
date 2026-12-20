from __future__ import annotations

import asyncio
import base64
import json
import logging
import uuid
from typing import Any, Awaitable, Callable, Optional, TypeVar

import httpx

from core.config import (
    BRIDGE_MAX_CONNECTIONS,
    BRIDGE_MAX_KEEPALIVE,
    MAX_MEMORY_CHARS,
)
from core.correlation import get_correlation_id

logger = logging.getLogger(__name__)

T = TypeVar("T")

TRANSIENT_HTTP_STATUSES = {502, 503, 504}
TRANSIENT_MAX_RETRIES = 3
TRANSIENT_RETRY_DELAY_SECONDS = 2.0
TRANSIENT_RETRY_DELAYS = (2.0, 5.0, 10.0)


class BridgeGenerationError(RuntimeError):
    """Error generasi yang dikirim lewat event SSE dari /generate/stream."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


class GenerationCancelled(RuntimeError):
    """Generate dibatalkan dari sisi klien (mis. tombol Regenerate)."""


class GenerationToken:
    """Token pembatalan per chat/giliran berbasis ``asyncio.Event``."""

    def __init__(self, chat_id: str = "") -> None:
        self.id = uuid.uuid4().hex
        self.chat_id = chat_id
        self._event = asyncio.Event()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> None:
        self._event.set()

    async def wait(self) -> None:
        await self._event.wait()


async def _sleep_or_cancel(delay: float, token: Optional[GenerationToken]) -> None:
    if token is None:
        await asyncio.sleep(delay)
        return
    if delay <= 0:
        await asyncio.sleep(0)
        return
    try:
        await asyncio.wait_for(token.wait(), timeout=delay)
    except asyncio.TimeoutError:
        pass


async def _await_or_cancel(
    awaitable: Awaitable[T], token: Optional[GenerationToken]
) -> T:
    """Await operasi sambil tetap responsif terhadap pembatalan token."""
    if token is None:
        return await awaitable
    if token.cancelled:
        close = getattr(awaitable, "close", None)
        if callable(close):
            close()
        raise GenerationCancelled()
    work = asyncio.ensure_future(awaitable)
    waiter = asyncio.ensure_future(token.wait())
    try:
        done, _ = await asyncio.wait(
            {work, waiter}, return_when=asyncio.FIRST_COMPLETED
        )
        if work in done:
            return work.result()
        work.cancel()
        try:
            await work
        except (asyncio.CancelledError, Exception):
            pass
        raise GenerationCancelled()
    finally:
        if not waiter.done():
            waiter.cancel()
        if not work.done():
            work.cancel()


async def _iter_lines_or_cancel(
    response: Any, token: Optional[GenerationToken]
):
    iterator = response.aiter_lines().__aiter__()
    while True:
        try:
            yield await _await_or_cancel(iterator.__anext__(), token)
        except StopAsyncIteration:
            return


def is_transient_bridge_error(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in TRANSIENT_HTTP_STATUSES
    if isinstance(exc, BridgeGenerationError):
        return exc.status_code in TRANSIENT_HTTP_STATUSES
    return isinstance(exc, (httpx.TimeoutException, httpx.TransportError))


def _is_safe_nonstream_retry(exc: BaseException) -> bool:
    """True hanya bila POST /generate pasti belum menyimpan pesan assistant.

    - ConnectError/ConnectTimeout terjadi sebelum request terkirim.
    - HTTPStatusError dari bridge dengan field ``code`` adalah error sebelum
      tahap persistensi (PerchanceError). Respons 502/503/504 tanpa ``code``
      bisa berasal dari proxy setelah server menyimpan, jadi tidak di-retry.
    - Timeout/putus koneksi di tengah request bersifat ambigu: cek balasan
      tersimpan dulu, tetapi jangan kirim ulang request.
    """
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        try:
            body = exc.response.json()
        except (ValueError, TypeError):
            return False
        return isinstance(body, dict) and bool(body.get("code"))
    return False


def _retry_delay(attempt: int, *, fallback: float = TRANSIENT_RETRY_DELAY_SECONDS) -> float:
    if attempt < len(TRANSIENT_RETRY_DELAYS):
        return TRANSIENT_RETRY_DELAYS[attempt]
    return fallback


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
        max_connections: Optional[int] = None,
        max_keepalive: Optional[int] = None,
    ) -> None:
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        resolved_max_connections = (
            BRIDGE_MAX_CONNECTIONS
            if max_connections is None
            else max(1, int(max_connections))
        )
        resolved_max_keepalive = (
            BRIDGE_MAX_KEEPALIVE
            if max_keepalive is None
            else max(0, int(max_keepalive))
        )
        self._limits = httpx.Limits(
            max_connections=resolved_max_connections,
            max_keepalive_connections=resolved_max_keepalive,
            keepalive_expiry=30.0,
        )

        async def _inject_correlation_id(request: httpx.Request) -> None:
            correlation_id = get_correlation_id()
            if correlation_id and "X-Correlation-ID" not in request.headers:
                request.headers["X-Correlation-ID"] = correlation_id

        kwargs: dict[str, Any] = {
            "event_hooks": {"request": [_inject_correlation_id]},
            "limits": self._limits,
        }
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
        self._active_generations: dict[str, GenerationToken] = {}

    def begin_generation(self, chat_id: str) -> GenerationToken:
        """Daftarkan token aktif untuk chat; token lama otomatis dibatalkan."""
        previous = self._active_generations.get(chat_id)
        if previous is not None:
            previous.cancel()
        token = GenerationToken(chat_id)
        self._active_generations[chat_id] = token
        return token

    def cancel_active(self, chat_id: str) -> bool:
        """Batalkan generate aktif untuk chat (bila ada)."""
        token = self._active_generations.get(chat_id)
        if token is None:
            return False
        token.cancel()
        return True

    def end_generation(self, chat_id: str, token: GenerationToken) -> None:
        """Lepas token aktif bila masih token yang sama."""
        current = self._active_generations.get(chat_id)
        if current is token:
            self._active_generations.pop(chat_id, None)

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

    async def buat_lore(
        self,
        remote_char_id: str,
        *,
        keys: list[str],
        content: str,
        position: str = "before",
        priority: int = 0,
        enabled: bool = True,
        comment: str = "",
    ) -> dict[str, Any]:
        res = await self.client.post(
            f"/v1/characters/{remote_char_id}/lore",
            json={
                "keys": list(keys),
                "content": content,
                "position": position,
                "priority": priority,
                "enabled": enabled,
                "comment": comment,
            },
        )
        res.raise_for_status()
        try:
            data = res.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    async def patch_lore(self, lore_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        res = await self.client.patch(f"/v1/lore/{lore_id}", json=payload)
        res.raise_for_status()
        try:
            data = res.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    async def tambah_lore(self, remote_char_id: str, lore_items: list[dict[str, Any]]) -> None:
        for item in lore_items:
            await self.buat_lore(
                remote_char_id,
                keys=item["keys"],
                content=item["content"],
                position=item.get("position", "before"),
                priority=int(item.get("priority", 0)),
                enabled=bool(item.get("enabled", True)),
                comment=str(item.get("comment", "")),
            )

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
        self,
        chat_id: str,
        char_name: str,
        extra_instruction: str = "",
        token: Optional[GenerationToken] = None,
    ) -> str:
        if token is not None and token.cancelled:
            raise GenerationCancelled()
        payload = self._generate_payload(char_name, extra_instruction)

        async def _post_once() -> str:
            gen_res = await _await_or_cancel(
                self.client.post(f"/v1/chats/{chat_id}/generate", json=payload),
                token,
            )
            gen_res.raise_for_status()
            return self._extract_reply(gen_res.json())

        # Lock hanya di transaksi terluar. Server menyimpan pesan assistant
        # sebelum mengirim respons, jadi timeout/putus koneksi di tengah jalan
        # TIDAK boleh langsung di-retry: cek dulu balasan yang sudah tersimpan
        # (baseline diambil di dalam lock agar tidak mendahului generate lain).
        async with self._queue_lock:
            if token is not None and token.cancelled:
                raise GenerationCancelled()
            baseline_id = await _await_or_cancel(
                self._snapshot_last_message_id(chat_id), token
            )
            attempt = 0
            while True:
                if token is not None and token.cancelled:
                    raise GenerationCancelled()
                try:
                    result = await _post_once()
                except GenerationCancelled:
                    raise
                except Exception as exc:
                    if token is not None and token.cancelled:
                        raise GenerationCancelled()
                    if not is_transient_bridge_error(exc):
                        raise
                    safe_retry = _is_safe_nonstream_retry(exc)
                    if not safe_retry:
                        saved = await self._find_saved_reply_after(
                            chat_id, baseline_id
                        )
                        if saved:
                            logger.info(
                                "[GENERATE RECOVERY] chat=%s memakai balasan "
                                "tersimpan setelah error ambigu: %s",
                                chat_id,
                                type(exc).__name__,
                            )
                            return saved
                        # Error ambigu tanpa bukti tersimpan: jangan kirim ulang
                        # POST /generate karena bisa membuat pesan assistant ganda.
                        raise
                    if attempt >= TRANSIENT_MAX_RETRIES:
                        raise
                    delay = _retry_delay(attempt)
                    attempt += 1
                    logger.warning(
                        "[GENERATE RETRY] chat=%s percobaan %d/%d jeda %.1fs: %s",
                        chat_id,
                        attempt,
                        TRANSIENT_MAX_RETRIES,
                        delay,
                        str(exc)[:200],
                    )
                    await _sleep_or_cancel(delay, token)
                    if token is not None and token.cancelled:
                        raise GenerationCancelled()
                else:
                    if token is not None and token.cancelled:
                        raise GenerationCancelled()
                    return result

    async def _snapshot_last_message_id(self, chat_id: str) -> Optional[str]:
        """ID pesan terakhir sebelum generate, untuk mendeteksi balasan tersimpan."""
        try:
            res = await self.client.get(
                f"/v1/chats/{chat_id}/messages", params={"limit": 1}
            )
            if res.status_code == 200:
                data = res.json()
                if isinstance(data, list) and data:
                    last = data[-1]
                    if isinstance(last, dict):
                        value = last.get("id")
                        return str(value) if value else None
        except (httpx.HTTPError, ValueError):
            pass
        return None

    async def _find_saved_reply_after(
        self, chat_id: str, baseline_id: Optional[str], limit: int = 6
    ) -> Optional[str]:
        """Cari balasan assistant baru bila koneksi putus setelah server menyimpan."""
        if baseline_id is None:
            return None
        try:
            messages = await self.ambil_pesan_terakhir(chat_id, limit=limit)
        except Exception:
            return None
        for message in reversed(messages or []):
            if not isinstance(message, dict):
                continue
            msg_id = message.get("id")
            if msg_id and str(msg_id) == baseline_id:
                break
            if message.get("role") != "assistant":
                continue
            content = (message.get("content") or message.get("text") or "").strip()
            if content:
                return content
        return None

    async def generate_balasan_stream(
        self,
        chat_id: str,
        char_name: str,
        extra_instruction: str = "",
        on_token: Optional[Callable[[str], Awaitable[None]]] = None,
        on_retry: Optional[Callable[[], Awaitable[None]]] = None,
        token: Optional[GenerationToken] = None,
    ) -> str:
        """Stream balasan via SSE /generate/stream, panggil on_token tiap chunk."""
        if token is not None and token.cancelled:
            raise GenerationCancelled()
        payload = self._generate_payload(char_name, extra_instruction)
        async with self._queue_lock:
            if token is not None and token.cancelled:
                raise GenerationCancelled()
            return await self._stream_with_retry(
                chat_id, payload, on_token, on_retry=on_retry, token=token
            )

    async def _stream_with_retry(
        self,
        chat_id: str,
        payload: dict[str, Any],
        on_token: Optional[Callable[[str], Awaitable[None]]] = None,
        *,
        on_retry: Optional[Callable[[], Awaitable[None]]] = None,
        token: Optional[GenerationToken] = None,
    ) -> str:
        attempt = 0
        if token is not None and token.cancelled:
            raise GenerationCancelled()
        baseline_id = await _await_or_cancel(
            self._snapshot_last_message_id(chat_id), token
        )
        while True:
            if token is not None and token.cancelled:
                raise GenerationCancelled()
            tokens: list[str] = []
            final_text = ""
            emitted = False
            try:
                async with self.client.stream(
                    "POST", f"/v1/chats/{chat_id}/generate/stream", json=payload
                ) as res:
                    res.raise_for_status()
                    async for raw_line in _iter_lines_or_cancel(res, token):
                        if token is not None and token.cancelled:
                            await res.aclose()
                            raise GenerationCancelled()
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
                                if token is not None and token.cancelled:
                                    await res.aclose()
                                    raise GenerationCancelled()
                                tokens.append(text)
                                emitted = True
                                if on_token is not None:
                                    await on_token(text)
                                if token is not None and token.cancelled:
                                    await res.aclose()
                                    raise GenerationCancelled()
                        elif event_type == "done":
                            if token is not None and token.cancelled:
                                await res.aclose()
                                raise GenerationCancelled()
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

                if token is not None and token.cancelled:
                    raise GenerationCancelled()
                return final_text or "".join(tokens).strip()
            except GenerationCancelled:
                raise
            except Exception as exc:
                if token is not None and token.cancelled:
                    raise GenerationCancelled()
                if (
                    not is_transient_bridge_error(exc)
                    or attempt >= TRANSIENT_MAX_RETRIES
                ):
                    raise
                # Putus koneksi bisa terjadi setelah bridge sempat menyimpan balasan.
                # Cek dulu agar retry tidak membuat pesan assistant ganda.
                if not isinstance(exc, BridgeGenerationError):
                    saved = await self._find_saved_reply_after(chat_id, baseline_id)
                    if saved:
                        return saved
                if token is not None and token.cancelled:
                    raise GenerationCancelled()
                # Retry transient juga setelah token parsial. Bila caller menyediakan
                # on_retry (dipakai bot untuk reset preview), panggil untuk bersihkan
                # tampilan sebelum mencoba generate ulang.
                if emitted and on_retry is None:
                    logger.warning(
                        "[STREAM RETRY] chat=%s retry setelah token parsial tanpa on_retry",
                        chat_id,
                    )
                delay = _retry_delay(attempt)
                attempt += 1
                logger.warning(
                    "[STREAM RETRY] chat=%s percobaan %d/%d jeda %.1fs: %s",
                    chat_id,
                    attempt,
                    TRANSIENT_MAX_RETRIES,
                    delay,
                    str(exc)[:200],
                )
                if on_retry is not None:
                    try:
                        await on_retry()
                    except Exception:
                        pass
                await _sleep_or_cancel(delay, token)
                if token is not None and token.cancelled:
                    raise GenerationCancelled()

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
