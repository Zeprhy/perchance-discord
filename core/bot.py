from __future__ import annotations

import asyncio
import inspect
import logging
import re
import time
from collections.abc import Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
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
from core import config as core_config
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
from ui.formatter import (
    build_formatted_payloads,
    embed_color_for_session,
    send_formatted_reply,
)
from ui.views import RPResponseView

logger = logging.getLogger(__name__)

STREAM_PREFIX_RE = re.compile(r"^\s*\[\[[^\]\n]+\]\]\s*:\s*")
IDENTITY_PLACEHOLDER_RE = re.compile(r"\{\{\s*(char|user)\s*\}\}", re.IGNORECASE)


@dataclass(frozen=True)
class InteractionContext:
    """Konteks satu interaksi yang immutable; tidak ada state global mutable."""

    speaker: str
    recipient: str
    speaker_char_id: str = ""
    recipient_char_id: str = ""
    channel_id: Optional[int] = None
    scene_context: str = ""
    shared_history: tuple[tuple[str, str, str], ...] = ()
    personal_context: str = ""
    identity_check: bool = True

    @property
    def speaker_tag(self) -> str:
        return f"[SPEAKER: {self.speaker}]"

    @property
    def recipient_tag(self) -> str:
        return f"[RECIPIENT: {self.recipient}]"

    @property
    def speaker_char(self) -> str:
        return self.speaker

    @property
    def recipient_char(self) -> str:
        return self.recipient

    @property
    def shared_dialogue_history(self) -> tuple[tuple[str, str, str], ...]:
        return self.shared_history

    def resolve_placeholders(self, text: str) -> str:
        """Resolve {{char}} -> pembicara dan {{user}} -> penerima interaksi ini."""
        def replace(match: re.Match[str]) -> str:
            token = match.group(1).lower()
            return self.speaker if token == "char" else self.recipient

        return IDENTITY_PLACEHOLDER_RE.sub(replace, str(text or ""))

    def shared_history_block(self) -> str:
        if not self.shared_history:
            return ""
        lines = ["[RIWAYAT DIALOG BERSAMA]"]
        for speaker, text, char_id in self.shared_history[-10:]:
            label = speaker or "Karakter"
            if char_id:
                label = f"{label} ({char_id})"
            lines.append(f"- {label}: {text[:350]}")
        return "\n".join(lines)

    @property
    def identity_block(self) -> str:
        lines = [
            "[IDENTITAS INTERAKSI]",
            self.speaker_tag,
            self.recipient_tag,
        ]
        if self.speaker_char_id:
            lines.append(f"[SPEAKER_ID: {self.speaker_char_id}]")
        if self.recipient_char_id:
            lines.append(f"[RECIPIENT_ID: {self.recipient_char_id}]")
        if self.identity_check:
            lines.append(
                f"Kamu adalah {self.speaker}. Penerima adalah {self.recipient}."
            )
            lines.append(
                f"Hanya tulis dialog dan aksi sebagai {self.speaker}; jangan menulis "
                f"dialog, aksi, atau sudut pandang {self.recipient} maupun karakter lain."
            )
        return "\n".join(lines)

    def prompt_block(self) -> str:
        parts = [self.identity_block]
        if self.personal_context.strip():
            parts.append(
                "[KONTEKS PRIBADI KARAKTER]\n"
                + self.resolve_placeholders(self.personal_context.strip())
            )
        if self.scene_context.strip():
            parts.append(self.resolve_placeholders(self.scene_context.strip()))
        history = self.shared_history_block()
        if history:
            parts.append(history)
        return "\n\n".join(parts)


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

    def _shared_dialogue_block(self, channel: Any) -> str:
        """Blok riwayat dialog bersama lintas karakter; aman untuk group lama."""
        group = getattr(self, "group", None)
        if group is None or channel is None:
            return ""
        formatter = getattr(group, "format_shared_dialogue_history", None)
        if callable(formatter):
            try:
                return formatter(channel) or ""
            except Exception:
                return ""
        getter = getattr(group, "shared_dialogue_history", None)
        if not callable(getter):
            return ""
        try:
            entries = getter(channel) or ()
        except Exception:
            return ""
        if not entries:
            return ""
        lines = ["[RIWAYAT DIALOG BERSAMA]"]
        for entry in entries:
            if isinstance(entry, Mapping):
                lines.append(f"- {entry.get('speaker', 'Karakter')}: {entry.get('text', '')}")
        return "\n".join(lines)

    def _note_scene_participation(self, channel: Any) -> None:
        """Tandai karakter ini aktif di scene setelah aksi berhasil terkirim."""
        group = getattr(self, "group", None)
        if group is None or channel is None:
            return
        noter = getattr(group, "note_active_character", None)
        if not callable(noter):
            return
        char_id = getattr(self, "char_id", "")
        if not char_id:
            return
        try:
            noter(channel, char_id)
        except Exception:
            pass

    def _record_shared_dialogue(self, channel: Any, text: str) -> None:
        """Catat dialog yang dihasilkan karakter ke riwayat bersama coordinator."""
        group = getattr(self, "group", None)
        if group is None or channel is None:
            return
        recorder = getattr(group, "record_shared_dialogue", None)
        if not callable(recorder):
            return
        try:
            recorder(
                channel,
                self.card.get("name", getattr(self, "char_id", "Karakter")),
                text,
                getattr(self, "char_id", ""),
            )
        except Exception:
            pass

    @staticmethod
    def _identity_parts(value: Any, fallback_name: str, fallback_id: str = "") -> tuple[str, str]:
        if value is None:
            return fallback_name, fallback_id
        if isinstance(value, str):
            return value.strip() or fallback_name, fallback_id
        if isinstance(value, dict):
            name = str(value.get("name") or value.get("char_id") or fallback_name).strip()
            return name or fallback_name, str(value.get("char_id") or fallback_id)
        card = getattr(value, "card", None)
        name = ""
        if isinstance(card, dict):
            name = str(card.get("name") or "").strip()
        if not name:
            name = str(
                getattr(value, "display_name", None)
                or getattr(value, "name", None)
                or fallback_name
            ).strip()
        return name or fallback_name, str(getattr(value, "char_id", "") or fallback_id)

    @staticmethod
    def _normalize_shared_history(
        shared_history: Any,
    ) -> tuple[tuple[str, str, str], ...]:
        if shared_history is None:
            return ()
        if isinstance(shared_history, str):
            entries: list[tuple[str, str, str]] = []
            for raw_line in shared_history.splitlines():
                line = raw_line.strip()
                if not line or line.startswith("["):
                    continue
                if line.startswith("- "):
                    line = line[2:].strip()
                if ":" in line:
                    speaker_part, text = line.split(":", 1)
                    speaker = speaker_part.strip()
                    char_id = ""
                    # Format: "Nama (char_id): teks" — ekstrak char_id di dalam kurung.
                    if "(" in speaker and speaker.endswith(")"):
                        char_id = speaker[speaker.rindex("(") + 1 : -1].strip()
                        speaker = speaker[: speaker.rindex("(")].strip()
                else:
                    speaker, text, char_id = "", line, ""
                if text.strip():
                    entries.append(
                        (
                            speaker.strip() or "Karakter",
                            text.strip()[:500],
                            char_id,
                        )
                    )
            return tuple(entries)
        normalized: list[tuple[str, str, str]] = []
        for item in shared_history:
            char_id = ""
            if isinstance(item, Mapping):
                speaker = str(item.get("speaker") or "Karakter")
                raw_text = str(item.get("text") or "")
                char_id = str(item.get("char_id") or "")
            elif isinstance(item, (tuple, list)) and len(item) >= 2:
                speaker = str(item[0] or "Karakter")
                raw_text = str(item[1] or "")
                if len(item) >= 3:
                    char_id = str(item[2] or "")
            else:
                speaker, raw_text = "Karakter", str(item or "")
            if raw_text.strip():
                normalized.append(
                    (
                        speaker.strip() or "Karakter",
                        raw_text.strip()[:500],
                        char_id.strip(),
                    )
                )
        return tuple(normalized)

    def _supports_interaction_context(self) -> bool:
        group = getattr(self, "group", None)
        return group is not None and callable(getattr(group, "scene_context", None))

    def _build_interaction_context(
        self,
        speaker_char: Any = None,
        recipient_char: Any = None,
        scene_context: str = "",
        shared_history: Any = None,
        personal_context: str = "",
        *,
        channel: Any = None,
    ) -> InteractionContext:
        """Bangun InteractionContext immutable untuk satu interaksi."""
        card = getattr(self, "card", None)
        card_name = card.get("name") if isinstance(card, dict) else ""
        fallback_name = str(card_name or getattr(self, "char_id", "Karakter"))
        speaker, speaker_id = self._identity_parts(
            speaker_char if speaker_char is not None else self,
            fallback_name,
            str(getattr(self, "char_id", "")),
        )
        recipient, recipient_id = self._identity_parts(recipient_char, "User", "")
        channel_id: Optional[int] = None
        if channel is not None:
            raw_channel = getattr(channel, "id", channel)
            try:
                channel_id = int(raw_channel)
            except (TypeError, ValueError):
                channel_id = None
        return InteractionContext(
            speaker=speaker,
            recipient=recipient or "User",
            speaker_char_id=speaker_id,
            recipient_char_id=recipient_id,
            channel_id=channel_id,
            scene_context=str(scene_context or "").strip(),
            shared_history=self._normalize_shared_history(shared_history),
            personal_context=str(personal_context or "").strip(),
            identity_check=bool(
                getattr(core_config, "CHARACTER_IDENTITY_CHECK", True)
            ),
        )

    async def generate_initiative(
        self,
        channel: Any,
        message: Any,
        user_name: str,
        user_persona: str,
        prompt: str,
        *,
        recipient_char: Any = None,
    ) -> Optional[str]:
        """Karakter memulai topik sendiri tanpa pesan user baru.

        Berbeda dari ``kirim_dan_balas``: tidak mengirim pesan user palsu ke
        bridge, jadi histori RP tetap bersih. ``recipient_char`` dipakai untuk
        percakapan karakter-ke-karakter agar tag penerima tidak salah ke user.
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
                shared_history = self._shared_dialogue_block(channel)
                group_context = ""
                if self.group is not None:
                    collector = getattr(self.group, "collect_context", None)
                    if callable(collector):
                        try:
                            group_context = (
                                await collector(
                                    self,
                                    channel,
                                    exclude_message_id=getattr(message, "id", None),
                                )
                                or ""
                            )
                        except Exception:
                            group_context = ""
                interaction_ctx = None
                interaction_block = ""
                if self._supports_interaction_context():
                    interaction_ctx = self._build_interaction_context(
                        self,
                        recipient_char if recipient_char is not None else user_name,
                        scene_context,
                        shared_history,
                        overlay or roleplay_context,
                        channel=channel,
                    )
                    interaction_block = interaction_ctx.identity_block
                resolved_prompt = (
                    interaction_ctx.resolve_placeholders(prompt)
                    if interaction_ctx is not None
                    else prompt
                )
                extra_parts = [
                    part.strip()
                    for part in (
                        interaction_block,
                        roleplay_context,
                        continuity_warning,
                        scene_context,
                        group_context,
                        shared_history,
                        overlay,
                        memory_context,
                        language_instruction() if get_language() != "id" else "",
                        dialogue_length_instruction(),
                        VN_INSTRUCTION if vn_enabled else "",
                        resolved_prompt,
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
                self._record_shared_dialogue(channel, reply_text)
                self._note_scene_participation(channel)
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

    async def generate_pair_reply(
        self,
        channel: Any,
        message: Any,
        source_bot: Any,
        source_text: str,
        user_name: str,
        user_persona: str,
        *,
        prompt: str = "",
        scene_context: str = "",
        shared_history: Any = None,
        group_depth: int = 1,
        group_visited: Optional[frozenset[str]] = None,
        fallback_message: Any = None,
    ) -> Optional[str]:
        """Tanggapi dialog karakter lain lewat pipeline pasangan khusus.

        Tidak memanggil ``_kirim_dan_generate``/``kirim_dan_balas`` karena itu
        akan mengirim dialog karakter sebagai pesan user palsu ke bridge.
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
                if not scene_context and self.group is not None:
                    scene_fn = getattr(self.group, "scene_context", None)
                    if callable(scene_fn):
                        try:
                            scene_context = scene_fn(channel) or ""
                        except Exception:
                            scene_context = ""
                if shared_history is None:
                    shared_history = self._shared_dialogue_block(channel)
                context = self._build_interaction_context(
                    self,
                    source_bot if source_bot is not None else user_name,
                    scene_context,
                    shared_history,
                    overlay or roleplay_context,
                    channel=channel,
                )
                reaction_prompt = prompt or (
                    f'[REAKSI KARAKTER LAIN: {context.recipient} baru saja berkata di '
                    f'adegan yang sama: "{source_text}". Tanggapi secara natural dan '
                    f"singkat sebagai {context.speaker}, selaraskan dengan adegan terkini. "
                    "Jangan menulis dialog/aksi untuk karakter lain.]"
                )
                extra_parts = [
                    part.strip()
                    for part in (
                        context.identity_block,
                        roleplay_context,
                        continuity_warning,
                        context.scene_context,
                        context.shared_history_block(),
                        overlay,
                        memory_context,
                        language_instruction() if get_language() != "id" else "",
                        dialogue_length_instruction(),
                        VN_INSTRUCTION if vn_enabled else "",
                        context.resolve_placeholders(reaction_prompt),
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
                sent = None
                try:
                    sent = await send_formatted_reply(
                        message,
                        reply_text,
                        view=reply_view,
                        embed_color=embed_color,
                    )
                except Exception as exc:
                    logger.warning(
                        "[PAIR %s] Gagal membalas pesan referensi: %s",
                        self.card.get("name", "?"),
                        exc,
                    )
                if (
                    sent is None
                    and fallback_message is not None
                    and fallback_message is not message
                ):
                    try:
                        sent = await send_formatted_reply(
                            fallback_message,
                            reply_text,
                            view=reply_view,
                            embed_color=embed_color,
                        )
                    except Exception as exc:
                        logger.warning(
                            "[PAIR %s] Gagal membalas pesan fallback: %s",
                            self.card.get("name", "?"),
                            exc,
                        )
                if sent is None:
                    sender = getattr(channel, "send", None)
                    if callable(sender):
                        try:
                            payloads = build_formatted_payloads(
                                reply_text, embed_color=embed_color
                            )
                            for index, payload in enumerate(payloads):
                                send_kwargs: dict[str, Any] = {}
                                if (
                                    reply_view is not None
                                    and index == len(payloads) - 1
                                ):
                                    send_kwargs["view"] = reply_view
                                if "embed" in payload:
                                    sent = await sender(
                                        embed=payload["embed"], **send_kwargs
                                    )
                                else:
                                    sent = await sender(
                                        payload["content"], **send_kwargs
                                    )
                        except Exception as exc:
                            logger.warning(
                                "[PAIR %s] Fallback kirim ke channel gagal: %s",
                                self.card.get("name", "?"),
                                exc,
                            )
                            sent = None
                if sent is None:
                    return None
                if hasattr(reply_view, "attach_message"):
                    reply_view.attach_message(sent)
                channel_id = getattr(channel, "id", 0)
                self._last_reply_messages[channel_id] = sent
                self._record_shared_dialogue(channel, reply_text)
                self._note_scene_participation(channel)
                await self._set_active_reply_view(channel_id, sent, reply_view)
                return reply_text
            except (httpx.HTTPStatusError, BridgeGenerationError) as exc:
                if isinstance(exc, httpx.HTTPStatusError):
                    status = exc.response.status_code
                else:
                    status = exc.status_code
                logger.warning(
                    "[PAIR %s] HTTP %s saat menanggapi karakter lain.",
                    self.card["name"],
                    status,
                )
                return None
            except Exception as exc:
                logger.warning(
                    "[PAIR %s] Gagal menanggapi karakter lain: %s",
                    self.card["name"],
                    exc,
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
                    shared_history = self._shared_dialogue_block(message.channel)
                    interaction_ctx = None
                    interaction_block = ""
                    if self._supports_interaction_context():
                        interaction_ctx = self._build_interaction_context(
                            self,
                            user_name,
                            scene_context,
                            shared_history,
                            character_overlay or roleplay_context,
                            channel=message.channel,
                        )
                        interaction_block = interaction_ctx.identity_block
                    resolved_prompt_text = (
                        interaction_ctx.resolve_placeholders(prompt_text)
                        if interaction_ctx is not None
                        else prompt_text
                    )
                    extra_parts = [
                        part.strip()
                        for part in (
                            interaction_block,
                            scene_context,
                            group_context,
                            shared_history,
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
                        logger.debug(
                            "[GEN_IDENTITY] owner=%s speaker=%s chat_id=%s",
                            self.card.get("name", getattr(self, "char_id", "karakter")),
                            getattr(self, "char_id", "karakter"),
                            chat_id,
                        )
                        balasan = await self._kirim_dan_generate(
                            chat_id,
                            user_name,
                            user_persona,
                            resolved_prompt_text,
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
                        logger.debug(
                            "[SEND] bot=%s status=sent channel_id=%s",
                            self.card.get("name", getattr(self, "char_id", "karakter")),
                            getattr(message.channel, "id", None),
                        )
                        self._record_shared_dialogue(message.channel, reply_text)
                        self._note_scene_participation(message.channel)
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

        logger.debug(
            "[MSG_RECEIVED] msg_id=%s receiving_bot=%s mentions=%s raw_mentions=%s",
            str(getattr(message, "id", 0))[-4:],
            self.card.get("name", getattr(self, "char_id", "karakter")),
            [str(u.id)[-4:] for u in getattr(message, "mentions", [])],
            [str(r)[-4:] for r in getattr(message, "raw_mentions", [])],
        )

        user_name, user_persona = load_user_persona(
            DEFAULT_USER_NAME, DEFAULT_USER_PERSONA
        )

        parsed = parse_command(message.content)
        if parsed is not None:
            cmd, cmd_arg = parsed
            # Compute ref_msg for dynamic is_responder (pre-Phase A behavior)
            ref_msg: discord.Message | None = None
            if message.reference is not None:
                resolved = getattr(message.reference, "resolved", None)
                if resolved is None:
                    cached = getattr(message.reference, "cached_message", None)
                    if isinstance(cached, discord.Message):
                        ref_msg = cached
                    else:
                        try:
                            fetched = await message.channel.fetch_message(
                                message.reference.message_id
                            )
                            if isinstance(fetched, discord.Message):
                                ref_msg = fetched
                        except Exception:
                            pass
            is_responder = self.is_responder(message, ref_msg)
            handled = await handle_feature_command(
                bot=self,
                message=message,
                cmd=cmd,
                arg=cmd_arg,
                user_name=user_name,
                user_persona=user_persona,
                is_targeted=False,
                is_responder=is_responder,
            )
            if handled:
                return

        # Delegasi routing reaktif ke coordinator (pemilik tunggal claim/dispatch).
        # Coordinator melakukan claim message ID, activity tracking, resolusi
        # addressee, dan delegation ke CharacterBot yang tepat.
        if self.group is not None:
            await self.group.route_reactive(message, receiving_bot=self)
