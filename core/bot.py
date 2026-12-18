from __future__ import annotations

import asyncio
import logging
import re
from typing import Optional

import discord
import httpx

from commands.router import handle_feature_command
from core.bridge_client import PerchanceBridgeClient
from core.cache import file_signature
from core.config import (
    DEFAULT_USER_NAME,
    DEFAULT_USER_PERSONA,
    HISTORY_DIR,
)
from core.painter import ScenePainter
from core.prompts import (
    TRIGGER_PATH,
    load_triggers_for_character,
    load_user_persona,
)
from core.routing import choose_responder, parse_command
from core.session import CharacterSession
from core.triggers import TriggerRegistry
from ui.formatter import send_formatted_reply

logger = logging.getLogger(__name__)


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
        painter: ScenePainter,
        trigger_registry: TriggerRegistry,
        is_primary: bool = False,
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
        self.painter = painter
        self.trigger_registry = trigger_registry
        self.is_primary = is_primary
        self.turn_lock = asyncio.Lock()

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
        for attempt in range(2):
            try:
                await self.bridge.kirim_pesan(chat_id, user_name, prompt_text)
                return
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if attempt == 1:
                    raise
                await asyncio.sleep(2)

    async def _generate_retry(self, chat_id: str) -> str:
        for attempt in range(3):
            try:
                return await self.bridge.generate_balasan(chat_id, self.card["name"])
            except httpx.HTTPStatusError as exc:
                code = exc.response.status_code
                if code in (429, 502, 503) and attempt < 2:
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
    ) -> str:
        recovered = False
        while True:
            try:
                await self._kirim_pesan_retry(chat_id, user_name, prompt_text)
                return await self._generate_retry(chat_id)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404 and not recovered:
                    recovered = True
                    logger.warning(
                        "[RECOVER %s] Remote 404, membuat ulang sesi.", self.card["name"]
                    )
                    chat_id = await self.session.recover_after_404(user_name, user_persona)
                    continue
                raise

    async def kirim_dan_balas(
        self,
        message: discord.Message,
        prompt_text: str,
        user_name: str,
        user_persona: str,
        format_rp: bool = True,
    ) -> None:
        """Kirim pesan ke bridge, generate balasan, lalu balas ke Discord."""
        async with self.turn_lock:
            async with message.channel.typing():
                try:
                    chat_id = await self.session.ensure_ready(user_name, user_persona)
                    balasan = await self._kirim_dan_generate(
                        chat_id, user_name, user_persona, prompt_text
                    )
                    if not balasan:
                        balasan = "*(Tidak ada balasan teks yang diterima dari server bridge.)*"

                    if format_rp:
                        await send_formatted_reply(message, balasan)
                    else:
                        for i in range(0, len(balasan), 1950):
                            await message.reply(balasan[i : i + 1950])
                except httpx.HTTPStatusError as exc:
                    status = exc.response.status_code
                    body = exc.response.text[:300]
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
                    logger.warning("[TIMEOUT %s] Server terlalu lama merespons.", self.card["name"])
                    await message.reply("*(Server terlalu lama merespons. Coba lagi.)*")
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    logger.warning(
                        "[CONN ERROR %s] Bridge tidak bisa dihubungi.", self.card["name"]
                    )
                    await message.reply(
                        "*(Gagal terhubung ke server perchance-chat-api di port 8000. "
                        "Pastikan servernya aktif.)*"
                    )
                except Exception as exc:
                    logger.exception("[ERROR %s] %s", self.card["name"], exc)
                    await message.reply(f"*(Error saat memproses balasan: {type(exc).__name__})*")

    async def on_ready(self) -> None:
        self._refresh_triggers(force=True)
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

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or self.user is None:
            return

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

        await self.kirim_dan_balas(
            message, teks_user, user_name, user_persona, format_rp=True
        )
