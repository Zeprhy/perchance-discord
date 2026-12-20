from __future__ import annotations

import asyncio
import inspect
import logging
import re
import time
from contextlib import asynccontextmanager
from typing import Any, Optional

import discord
import httpx

from commands.router import handle_feature_command
from core.bridge_client import (
    BridgeGenerationError,
    GenerationCancelled,
    PerchanceBridgeClient,
)
from core.cache import file_signature
from core.cleanup import cleanup_orphan_remotes
from core.correlation import new_correlation_id, set_correlation_id
from core.config import (
    DEFAULT_USER_NAME,
    DEFAULT_USER_PERSONA,
    HISTORY_DIR,
    ORPHAN_CLEANUP_ENABLED,
    ORPHAN_CLEANUP_GRACE_SECONDS,
    STREAM_REPLIES,
)
from core.prompts import (
    TRIGGER_PATH,
    load_triggers_for_character,
    load_user_persona,
)
from core.routing import choose_responder, parse_command
from core.runtime_settings import (
    dialogue_length_instruction,
    get_language,
    is_vn_enabled,
    language_instruction,
)
from core.session import CharacterSession
from core.triggers import TriggerRegistry
from core.vn_choices import VN_INSTRUCTION, parse_vn_choices
from ui.formatter import embed_color_for_session, send_formatted_reply
from ui.views import RPResponseView

logger = logging.getLogger(__name__)

STREAM_PREFIX_RE = re.compile(r"^\s*\[\[[^\]\n]+\]\]\s*:\s*")


def _preview_stream_text(raw: str) -> str:
    text = STREAM_PREFIX_RE.sub("", raw or "", count=1).strip()
    if not text:
        return ""
    text = re.sub(r"\n{3,}", "\n\n", text)
    if len(text) > 1800:
        text = "…" + text[-1799:]
    return text


async def resolve_reference_message(message: discord.Message) -> Optional[discord.Message]:
    """Ambil pesan yang di-reply; fetch hanya jika belum ada di cache."""
    reference = message.reference
    if reference is None:
        return None

    resolved = reference.resolved
    if isinstance(resolved, discord.Message):
        return resolved

    cached = reference.cached_message
    if isinstance(cached, discord.Message):
        return cached

    message_id = reference.message_id
    if not message_id:
        return None
    try:
        fetched = await message.channel.fetch_message(message_id)
    except (discord.HTTPException, AttributeError, TypeError):
        return None
    return fetched if isinstance(fetched, discord.Message) else None


class CharacterBot(discord.Client):
    def __init__(
        self,
        *,
        char_id: str,
        card: dict,
        png_path: str,
        base_triggers: list[str],
        bridge: PerchanceBridgeClient,
        session: CharacterSession,
        trigger_registry: TriggerRegistry,
        group: Optional[Any] = None,
        is_primary: bool = False,
        shared_turn_lock: Optional[asyncio.Lock] = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.char_id = char_id
        self.card = card
        self.char_data = card  # alias kompatibilitas
        self.png_path = png_path
        self.base_triggers = base_triggers
        self.bridge = bridge
        self.session = session
        self.trigger_registry = trigger_registry
        self.group = group
        self.is_primary = is_primary
        self.turn_lock = asyncio.Lock()
        self._shared_turn_lock = shared_turn_lock
        self._last_reply_messages: dict[int, Any] = {}
        self._active_views: dict[int, tuple[Any, Any]] = {}
        self._orphan_cleanup_attempted = False

        self._trigger_signature: Optional[tuple[int, int]] = None
        self.trigger_names: list[str] = []
        self.trigger_patterns: list[re.Pattern[str]] = []
        self._refresh_triggers(force=True)

    def _refresh_triggers(self, force: bool = False) -> None:
        current_signature = file_signature(TRIGGER_PATH)
        if not force and current_signature == self._trigger_signature:
            return

        self._trigger_signature = current_signature
        file_triggers = load_triggers_for_character(self.char_id, self.card["name"])
        gabungan = self.base_triggers + file_triggers
        self.trigger_names = list(dict.fromkeys([n.strip() for n in gabungan if n and n.strip()]))
        self.trigger_patterns = [
            re.compile(rf"(?<!\w){re.escape(n)}(?!\w)", flags=re.IGNORECASE)
            for n in self.trigger_names
        ]

    def cocok_trigger_nama(self, teks: str) -> bool:
        self._refresh_triggers()
        return any(pattern.search(teks) for pattern in self.trigger_patterns)

    def is_any_character_triggered(self, teks: str) -> bool:
        return self.trigger_registry.matches(teks)

    def is_responder(
        self, message: discord.Message, ref_msg: Optional[discord.Message] = None
    ) -> bool:
        if self.user is None:
            return False

        bot_mentions = [u.id for u in message.mentions if getattr(u, "bot", False)]
        if ref_msg is None and message.reference is not None:
            candidate = message.reference.resolved or message.reference.cached_message
            if isinstance(candidate, discord.Message):
                ref_msg = candidate
        ref_is_bot = isinstance(ref_msg, discord.Message) and bool(
            getattr(ref_msg.author, "bot", False)
        )
        ref_author_id = ref_msg.author.id if ref_is_bot else None

        return choose_responder(
            is_self_primary=self.is_primary,
            is_dm=isinstance(message.channel, discord.DMChannel),
            self_id=self.user.id,
            bot_mention_ids=bot_mentions,
            ref_author_id=ref_author_id,
            ref_is_bot=ref_is_bot,
        )

    async def _kirim_pesan_retry(self, chat_id: str, user_name: str, prompt_text: str) -> None:
        # POST /messages tidak pernah di-retry otomatis: koneksi putus/timeout
        # bisa terjadi setelah bridge menyimpan pesan user sehingga retry
        # membuat pesan dobel. Biarkan pemanggil menampilkan error.
        await self.bridge.kirim_pesan(chat_id, user_name, prompt_text)

    @asynccontextmanager
    async def _shared_turn(self):
        """Gate antar-bot agar satu giliran kirim+generate tidak diselingi bot lain."""
        lock = getattr(self, "_shared_turn_lock", None)
        if lock is None:
            yield
            return
        async with lock:
            yield

    async def _generate_retry(
        self,
        chat_id: str,
        extra_instruction: str = "",
        on_token: Optional[Any] = None,
        on_retry: Optional[Any] = None,
        token: Optional[Any] = None,
    ) -> str:
        token_kwargs = {"token": token} if token is not None else {}
        for attempt in range(3):
            if token is not None and getattr(token, "cancelled", False):
                raise GenerationCancelled()
            try:
                if on_token is not None:
                    if getattr(self.bridge, "handles_transient_retry", False):
                        return await self.bridge.generate_balasan_stream(
                            chat_id,
                            self.card["name"],
                            extra_instruction=extra_instruction,
                            on_token=on_token,
                            on_retry=on_retry,
                            **token_kwargs,
                        )
                    return await self.bridge.generate_balasan_stream(
                        chat_id,
                        self.card["name"],
                        extra_instruction=extra_instruction,
                        on_token=on_token,
                        **token_kwargs,
                    )
                if extra_instruction:
                    return await self.bridge.generate_balasan(
                        chat_id,
                        self.card["name"],
                        extra_instruction=extra_instruction,
                        **token_kwargs,
                    )
                return await self.bridge.generate_balasan(
                    chat_id, self.card["name"], **token_kwargs
                )
            except GenerationCancelled:
                raise
            except (httpx.HTTPStatusError, BridgeGenerationError) as exc:
                if isinstance(exc, httpx.HTTPStatusError):
                    code = exc.response.status_code
                else:
                    code = exc.status_code
                # Hanya 429 yang aman di-retry di luar client: bridge menolak
                # sebelum generate/persist. 502/503/504 dan timeout/transport
                # ditangani client dengan rekonsiliasi pesan tersimpan agar
                # POST /generate tidak diulang setelah pesan assistant tersimpan.
                if code == 429 and attempt < 2:
                    if on_retry is not None:
                        try:
                            await on_retry()
                        except Exception:
                            pass
                    logger.warning(
                        "[RETRY %s] Generate HTTP %s, percobaan %d",
                        self.card["name"],
                        code,
                        attempt + 1,
                    )
                    await asyncio.sleep(2 if attempt == 0 else 5)
                    continue
                raise
        raise RuntimeError("generate_retry tidak mengembalikan hasil")

    async def _kirim_dan_generate(
        self,
        chat_id: str,
        user_name: str,
        user_persona: str,
        prompt_text: str,
        extra_instruction: str = "",
        on_token: Optional[Any] = None,
        on_retry: Optional[Any] = None,
        token: Optional[Any] = None,
    ) -> str:
        recovered = False
        async with self._shared_turn():
            while True:
                try:
                    await self._kirim_pesan_retry(chat_id, user_name, prompt_text)
                    return await self._generate_retry(
                        chat_id,
                        extra_instruction=extra_instruction,
                        on_token=on_token,
                        on_retry=on_retry,
                        token=token,
                    )
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code == 404 and not recovered:
                        recovered = True
                        logger.warning(
                            "[RECOVER %s] Remote 404, membuat ulang sesi.", self.card["name"]
                        )
                        chat_id = await self.session.recover_after_404(user_name, user_persona)
                        continue
                    raise

    async def generate_reply_only(
        self,
        message: discord.Message,
        prompt_text: str,
        user_name: str,
        user_persona: str,
        extra_instruction: str = "",
    ) -> str:
        """Kirim pesan ke chat utama lalu generate tanpa format RP (mis. mode HP)."""
        async with self.turn_lock:
            chat_id = await self.session.ensure_ready(user_name, user_persona)
            return await self._kirim_dan_generate(
                chat_id,
                user_name,
                user_persona,
                prompt_text,
                extra_instruction=extra_instruction,
            )

    async def generate_initiative(
        self,
        channel: Any,
        message: Any,
        user_name: str,
        user_persona: str,
        prompt: str,
    ) -> Optional[str]:
        """Karakter memulai topik sendiri tanpa pesan user baru.

        Berbeda dari ``kirim_dan_balas``: tidak mengirim pesan user palsu ke
        bridge, jadi histori RP tetap bersih.
        """
        async with self.turn_lock:
            try:
                chat_id = await self.session.ensure_ready(user_name, user_persona)
                context_fn = getattr(self.session, "roleplay_context", None)
                roleplay_context = context_fn(user_name) if callable(context_fn) else ""
                warn_fn = getattr(self.session, "continuity_warning", None)
                continuity_warning = warn_fn(self.group) if callable(warn_fn) else ""
                overlay_fn = getattr(self.session, "character_prompt", None)
                overlay = overlay_fn(user_name) if callable(overlay_fn) else ""
                memory_context = ""
                memory_fn = getattr(self.session, "memory_context", None)
                if callable(memory_fn):
                    try:
                        memory_context = await memory_fn() or ""
                    except Exception:
                        memory_context = ""
                vn_enabled = is_vn_enabled()
                scene_context = ""
                if self.group is not None:
                    scene_fn = getattr(self.group, "scene_context", None)
                    if callable(scene_fn):
                        try:
                            scene_context = scene_fn(channel) or ""
                        except Exception:
                            scene_context = ""
                extra_parts = [
                    part.strip()
                    for part in (
                        roleplay_context,
                        continuity_warning,
                        scene_context,
                        overlay,
                        memory_context,
                        language_instruction() if get_language() != "id" else "",
                        dialogue_length_instruction(),
                        VN_INSTRUCTION if vn_enabled else "",
                        prompt,
                    )
                    if part and part.strip()
                ]
                balasan = await self._generate_retry(
                    chat_id, extra_instruction="\n\n".join(extra_parts)
                )
                if not balasan:
                    return None

                reply_text = balasan
                vn_choices: list[Any] = []
                if vn_enabled:
                    reply_text, vn_choices = parse_vn_choices(balasan)

                reply_view = RPResponseView(self, choices=vn_choices, invoker_id=None)
                embed_color = embed_color_for_session(getattr(self, "session", None))
                sent = await send_formatted_reply(
                    message,
                    reply_text,
                    view=reply_view,
                    embed_color=embed_color,
                )
                if sent is None:
                    return None
                if hasattr(reply_view, "attach_message"):
                    reply_view.attach_message(sent)
                channel_id = getattr(channel, "id", 0)
                self._last_reply_messages[channel_id] = sent
                await self._set_active_reply_view(channel_id, sent, reply_view)
                return reply_text
            except (httpx.HTTPStatusError, BridgeGenerationError) as exc:
                if isinstance(exc, httpx.HTTPStatusError):
                    status = exc.response.status_code
                else:
                    status = exc.status_code
                logger.warning(
                    "[PROACTIVE %s] HTTP %s saat inisiatif.", self.card["name"], status
                )
                return None
            except Exception as exc:
                logger.warning(
                    "[PROACTIVE %s] Gagal memulai inisiatif: %s", self.card["name"], exc
                )
                return None

    async def kirim_dan_balas(
        self,
        message: discord.Message,
        prompt_text: str,
        user_name: str,
        user_persona: str,
        format_rp: bool = True,
        *,
        group_depth: int = 0,
        group_visited: Optional[frozenset[str]] = None,
        notify_group: bool = True,
        invoker_id: Optional[int] = None,
    ) -> Optional[str]:
        """Kirim pesan ke bridge, generate balasan, lalu balas ke Discord."""
        async with self.turn_lock:
            started_at = time.monotonic()
            async with message.channel.typing():
                preview: dict[str, Any] = {
                    "message": None,
                    "last_edit": 0.0,
                    "raw": "",
                }

                async def cleanup_preview() -> None:
                    preview_message = preview["message"]
                    preview["message"] = None
                    preview["raw"] = ""
                    preview["last_edit"] = 0.0
                    if preview_message is not None:
                        try:
                            await preview_message.delete()
                        except Exception:
                            pass

                async def on_token(chunk: str) -> None:
                    preview["raw"] += chunk
                    text = _preview_stream_text(preview["raw"])
                    if not text:
                        return
                    now = time.monotonic()
                    preview_message = preview["message"]
                    if preview_message is not None and (now - preview["last_edit"]) < 0.8:
                        return
                    try:
                        if preview_message is None:
                            preview["message"] = await message.reply(
                                text, mention_author=False
                            )
                        else:
                            await preview_message.edit(content=text)
                        preview["last_edit"] = now
                    except Exception:
                        pass

                try:
                    chat_id = await self.session.ensure_ready(user_name, user_persona)
                    group_context = ""
                    scene_context = ""
                    if self.group is not None:
                        group_context = await self.group.collect_context(
                            self,
                            message.channel,
                            exclude_message_id=getattr(message, "id", None),
                        )
                        scene_fn = getattr(self.group, "scene_context", None)
                        if callable(scene_fn):
                            try:
                                scene_context = scene_fn(message.channel) or ""
                            except Exception:
                                scene_context = ""
                    roleplay_context = ""
                    context_fn = getattr(self.session, "roleplay_context", None)
                    if callable(context_fn):
                        roleplay_context = context_fn(user_name) or ""
                    continuity_warning = ""
                    warn_fn = getattr(self.session, "continuity_warning", None)
                    if callable(warn_fn):
                        continuity_warning = warn_fn(self.group) or ""
                    character_overlay = ""
                    overlay_fn = getattr(self.session, "character_prompt", None)
                    if callable(overlay_fn):
                        character_overlay = overlay_fn(user_name) or ""
                    memory_context = ""
                    memory_fn = getattr(self.session, "memory_context", None)
                    if callable(memory_fn):
                        try:
                            memory_context = await memory_fn() or ""
                        except Exception:
                            memory_context = ""
                    vn_enabled = format_rp and is_vn_enabled()
                    dialogue_instruction = (
                        dialogue_length_instruction() if format_rp else ""
                    )
                    extra_parts = [
                        part.strip()
                        for part in (
                            scene_context,
                            group_context,
                            roleplay_context,
                            continuity_warning,
                            character_overlay,
                            memory_context,
                            language_instruction() if get_language() != "id" else "",
                            dialogue_instruction,
                            VN_INSTRUCTION if vn_enabled else "",
                        )
                        if part and part.strip()
                    ]
                    extra_instruction = "\n\n".join(extra_parts)
                    use_stream = bool(
                        STREAM_REPLIES
                        and hasattr(self.bridge, "generate_balasan_stream")
                    )
                    token = None
                    begin_generation = getattr(self.bridge, "begin_generation", None)
                    if callable(begin_generation):
                        token = begin_generation(chat_id)
                    try:
                        balasan = await self._kirim_dan_generate(
                            chat_id,
                            user_name,
                            user_persona,
                            prompt_text,
                            extra_instruction=extra_instruction,
                            on_token=on_token if use_stream else None,
                            on_retry=cleanup_preview if use_stream else None,
                            token=token,
                        )
                    finally:
                        if token is not None:
                            end_generation = getattr(
                                self.bridge, "end_generation", None
                            )
                            if callable(end_generation):
                                end_generation(chat_id, token)
                    await cleanup_preview()
                    if not balasan:
                        balasan = "*(Tidak ada balasan teks yang diterima dari server bridge.)*"

                    reply_text = balasan
                    vn_choices: list[Any] = []
                    if vn_enabled:
                        reply_text, vn_choices = parse_vn_choices(balasan)

                    sent = None
                    reply_view = None
                    if format_rp:
                        invoker = (
                            invoker_id
                            if invoker_id is not None
                            else getattr(getattr(message, "author", None), "id", None)
                        )
                        reply_view = RPResponseView(
                            self, choices=vn_choices, invoker_id=invoker
                        )
                        embed_color = embed_color_for_session(
                            getattr(self, "session", None)
                        )
                        sent = await send_formatted_reply(
                            message,
                            reply_text,
                            view=reply_view,
                            embed_color=embed_color,
                        )
                        if sent is not None and hasattr(reply_view, "attach_message"):
                            reply_view.attach_message(sent)
                    else:
                        for i in range(0, len(reply_text), 1950):
                            sent = await message.reply(reply_text[i : i + 1950])
                    if sent is not None:
                        channel_id = getattr(message.channel, "id", 0)
                        self._last_reply_messages[channel_id] = sent
                        logger.info(
                            "[REPLY %s] Balasan terkirim",
                            self.card.get(
                                "name", getattr(self, "char_id", "karakter")
                            ),
                            extra={
                                "event": "reply_sent",
                                "char_id": getattr(self, "char_id", ""),
                                "chat_id": chat_id,
                                "channel_id": channel_id,
                                "message_id": getattr(message, "id", None),
                                "duration_ms": int((time.monotonic() - started_at) * 1000),
                            },
                        )
                        if format_rp and reply_view is not None:
                            await self._set_active_reply_view(channel_id, sent, reply_view)
                        if notify_group and self.group is not None:
                            self.group.maybe_schedule_reactions(
                                self,
                                message.channel,
                                sent,
                                reply_text,
                                depth=group_depth,
                                visited=group_visited,
                            )
                    return reply_text
                except GenerationCancelled:
                    await cleanup_preview()
                    logger.info(
                        "[CANCEL %s] Generasi dibatalkan di sisi klien.",
                        self.card["name"],
                    )
                    return None
                except (httpx.HTTPStatusError, BridgeGenerationError) as exc:
                    await cleanup_preview()
                    if isinstance(exc, httpx.HTTPStatusError):
                        status = exc.response.status_code
                        body = exc.response.text[:300]
                    else:
                        status = exc.status_code
                        body = str(exc)[:300]
                    logger.warning(
                        "[HTTP ERROR %s] %s -> %s", self.card["name"], status, body
                    )
                    if status == 429:
                        reply_text = "*(Perchance sedang sibuk/rate limit. Coba lagi beberapa detik.)*"
                    elif status in (502, 503):
                        reply_text = (
                            "*(Perchance gagal memproses (verifikasi/browser). Coba lagi; "
                            "kalau berulang, restart Edge/bridge.)*"
                        )
                    else:
                        reply_text = f"*(Bridge mengembalikan status {status}.)*"
                    await message.reply(reply_text)
                except httpx.ReadTimeout:
                    await cleanup_preview()
                    logger.warning(
                        "[TIMEOUT %s] Server terlalu lama merespons.",
                        self.card["name"],
                        extra={
                            "event": "reply_timeout",
                            "char_id": getattr(self, "char_id", ""),
                            "message_id": getattr(message, "id", None),
                            "error_type": "ReadTimeout",
                        },
                    )
                    await message.reply("*(Server terlalu lama merespons. Coba lagi.)*")
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    await cleanup_preview()
                    logger.warning(
                        "[CONN ERROR %s] Bridge tidak bisa dihubungi.",
                        self.card["name"],
                        extra={
                            "event": "bridge_unavailable",
                            "char_id": getattr(self, "char_id", ""),
                            "message_id": getattr(message, "id", None),
                        },
                    )
                    await message.reply(
                        "*(Gagal terhubung ke server perchance-chat-api di port 8000. "
                        "Pastikan servernya aktif.)*"
                    )
                except httpx.TimeoutException:
                    await cleanup_preview()
                    logger.warning(
                        "[TIMEOUT %s] Request ke bridge timeout.",
                        self.card["name"],
                        extra={
                            "event": "reply_timeout",
                            "char_id": getattr(self, "char_id", ""),
                            "message_id": getattr(message, "id", None),
                        },
                    )
                    await message.reply("*(Koneksi ke bridge timeout. Coba lagi.)*")
                except httpx.TransportError as exc:
                    await cleanup_preview()
                    logger.warning(
                        "[BRIDGE PUTUS %s] %s",
                        self.card["name"],
                        type(exc).__name__,
                        extra={
                            "event": "bridge_disconnected",
                            "char_id": getattr(self, "char_id", ""),
                            "message_id": getattr(message, "id", None),
                            "error_type": type(exc).__name__,
                        },
                    )
                    await message.reply(
                        "*(Koneksi ke bridge terputus saat memproses. Coba lagi.)*"
                    )
                except Exception as exc:
                    await cleanup_preview()
                    logger.exception("[ERROR %s] %s", self.card["name"], exc)
                    await message.reply(f"*(Error saat memproses balasan: {type(exc).__name__})*")
                return None

    def _other_character_names(self, teks: str, message: Any = None) -> list[str]:
        names: list[str] = []
        registry = getattr(self, "trigger_registry", None)
        finder = getattr(registry, "other_names_mentioned", None)
        if callable(finder):
            try:
                for name in finder(teks, getattr(self, "trigger_names", []) or []):
                    if name and str(name) not in names:
                        names.append(str(name))
            except Exception:
                pass

        group = getattr(self, "group", None)
        resolver = getattr(group, "other_name_for_user", None)
        if callable(resolver) and message is not None:
            self_id = getattr(getattr(self, "user", None), "id", None)
            for mentioned in getattr(message, "mentions", []) or []:
                if not getattr(mentioned, "bot", False):
                    continue
                uid = getattr(mentioned, "id", None)
                if uid is None or uid == self_id:
                    continue
                try:
                    name = resolver(uid, self)
                except Exception:
                    name = ""
                if name and name not in names:
                    names.append(name)
        return names

    async def _catat_turn_rpg(self, other_names: list[str]) -> None:
        """Perbarui energy/cemburu/mood otomatis untuk giliran RP user."""
        session = getattr(self, "session", None)
        apply_turn = getattr(session, "apply_turn", None)
        if not callable(apply_turn):
            return
        try:
            result = apply_turn(other_names=other_names)
            if inspect.isawaitable(result):
                await result
        except Exception as exc:
            logger.warning(
                "[RPG %s] Gagal memperbarui status: %s",
                getattr(self, "card", {}).get("name", getattr(self, "char_id", "?")),
                exc,
            )

    async def _set_active_reply_view(
        self, channel_id: int, message: Any, view: Any
    ) -> None:
        """Simpan view terbaru; nonaktifkan tombol pada balasan sebelumnya."""
        views = getattr(self, "_active_views", None)
        if views is None:
            views = {}
            self._active_views = views
        previous = views.get(channel_id)
        if previous is not None:
            old_message, old_view = previous
            try:
                disable = getattr(old_view, "disable_all", None)
                if callable(disable):
                    disable()
                if old_message is not None and old_message is not message:
                    await old_message.edit(view=old_view)
            except Exception:
                pass
        views[channel_id] = (message, view)

    async def on_ready(self) -> None:
        self._refresh_triggers(force=True)
        if self.group is not None:
            self.group.bind_user(self)
        user_name, _ = load_user_persona(DEFAULT_USER_NAME, DEFAULT_USER_PERSONA)
        jumlah_lore = len(self.card.get("lorebook", []))
        logger.info(
            "[AKTIF] %s online sebagai %s | User: %s | Lorebook: %d | Trigger: %s",
            self.card["name"],
            self.user,
            user_name,
            jumlah_lore,
            self.trigger_names,
        )

        flag_avatar = HISTORY_DIR / f"{self.char_id}.avatar_set"
        if not flag_avatar.exists():
            try:
                with open(self.png_path, "rb") as img_file:
                    await self.user.edit(avatar=img_file.read())
                flag_avatar.parent.mkdir(parents=True, exist_ok=True)
                flag_avatar.touch()
                logger.info("[AVATAR] Foto profil %s berhasil dipasang!", self.card["name"])
            except Exception as exc:
                logger.info("[INFO] Lewati update avatar %s: %s", self.card["name"], exc)

        if self.is_primary and not self._orphan_cleanup_attempted:
            self._orphan_cleanup_attempted = True
            if ORPHAN_CLEANUP_ENABLED:
                try:
                    result = await cleanup_orphan_remotes(
                        self.bridge,
                        HISTORY_DIR,
                        grace_seconds=ORPHAN_CLEANUP_GRACE_SECONDS,
                    )
                    if result["chats"] or result["characters"]:
                        logger.info(
                            "[CLEANUP] Orphan remote dihapus: %d chat, %d karakter.",
                            len(result["chats"]),
                            len(result["characters"]),
                        )
                except Exception as exc:
                    logger.warning("[CLEANUP] Gagal bersihkan orphan remote: %s", exc)

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or self.user is None:
            return

        set_correlation_id(new_correlation_id())
        logger.info(
            "[MSG %s] Pesan diterima",
            self.card.get("name", getattr(self, "char_id", "karakter")),
            extra={
                "event": "message_received",
                "char_id": getattr(self, "char_id", ""),
                "channel_id": getattr(message.channel, "id", None),
                "message_id": getattr(message, "id", None),
            },
        )

        if self.group is not None:
            note_activity = getattr(self.group, "note_activity", None)
            if callable(note_activity):
                note_activity(message.channel, message)
            note_active = getattr(self.group, "note_active_character", None)
            if callable(note_active):
                note_active(message.channel, getattr(self, "char_id", ""))

        is_mentioned = self.user in message.mentions
        is_dm = isinstance(message.channel, discord.DMChannel)
        is_name_triggered = self.cocok_trigger_nama(message.content)

        ref_msg = await resolve_reference_message(message)
        is_reply = isinstance(ref_msg, discord.Message) and ref_msg.author == self.user

        teks_user = re.sub(
            r"[ \t]{2,}", " ", re.sub(rf"<@!?{self.user.id}>", "", message.content)
        ).strip()
        is_targeted = is_mentioned or is_reply or is_dm or is_name_triggered
        user_name, user_persona = load_user_persona(DEFAULT_USER_NAME, DEFAULT_USER_PERSONA)

        parsed = parse_command(message.content)
        if parsed is not None:
            cmd, cmd_arg = parsed
            handled = await handle_feature_command(
                bot=self,
                message=message,
                cmd=cmd,
                arg=cmd_arg,
                user_name=user_name,
                user_persona=user_persona,
                is_targeted=is_targeted,
                is_responder=self.is_responder(message, ref_msg),
            )
            if handled:
                return

        if not is_targeted or not teks_user:
            return

        other_names = self._other_character_names(teks_user, message)
        await self._catat_turn_rpg(other_names)

        await self.kirim_dan_balas(
            message, teks_user, user_name, user_persona, format_rp=True
        )
