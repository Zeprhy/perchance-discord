from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any, Optional

import discord

from core.config import (
    DEFAULT_USER_NAME,
    DEFAULT_USER_PERSONA,
    GROUP_CHAIN_MAX_DEPTH,
    GROUP_MAX_TARGETS_PER_REPLY,
    GROUP_REACTION_COOLDOWN,
    GROUP_RP_ENABLED,
)
from core.prompts import load_user_persona

logger = logging.getLogger(__name__)

MENTION_RE = re.compile(r"<@!?(\d+)>")


class RPGroupCoordinator:
    """Koordinasi group RP lintas bot: konteks adegan + reaksi berantai terbatas."""

    def __init__(
        self,
        *,
        enabled: Optional[bool] = None,
        max_depth: Optional[int] = None,
        max_targets: Optional[int] = None,
        cooldown: Optional[float] = None,
    ) -> None:
        self.enabled = GROUP_RP_ENABLED if enabled is None else enabled
        self.max_depth = GROUP_CHAIN_MAX_DEPTH if max_depth is None else max_depth
        self.max_targets = (
            GROUP_MAX_TARGETS_PER_REPLY if max_targets is None else max_targets
        )
        self.cooldown = GROUP_REACTION_COOLDOWN if cooldown is None else cooldown
        self._bots: dict[str, Any] = {}
        self._user_to_char: dict[int, str] = {}
        self._last_reaction: dict[tuple[int, int], float] = {}
        self._tasks: set[asyncio.Task[Any]] = set()

    def register(self, bot: Any) -> None:
        self._bots[bot.char_id] = bot

    def other_name_for_user(self, user_id: int, source_bot: Any) -> str:
        """Nama karakter lain berdasarkan ID user Discord (untuk pemicu cemburu)."""
        char_id = self._user_to_char.get(int(user_id or 0))
        if not char_id or char_id == getattr(source_bot, "char_id", None):
            return ""
        target = self._bots.get(char_id)
        if target is None:
            return ""
        return str(target.card.get("name") or char_id).strip()

    def bind_user(self, bot: Any) -> None:
        if bot.user is not None:
            self._user_to_char[int(bot.user.id)] = bot.char_id

    def name_for_author(self, author: Any) -> str:
        author_id = int(getattr(author, "id", 0) or 0)
        char_id = self._user_to_char.get(author_id)
        if char_id and char_id in self._bots:
            return str(self._bots[char_id].card.get("name") or char_id)
        return (
            getattr(author, "display_name", None)
            or getattr(author, "name", None)
            or "User"
        )

    def _replace_known_mentions(self, text: str) -> str:
        def replace(match: re.Match[str]) -> str:
            char_id = self._user_to_char.get(int(match.group(1)))
            if char_id and char_id in self._bots:
                return f"@{self._bots[char_id].card.get('name', char_id)}"
            return match.group(0)

        return MENTION_RE.sub(replace, text)

    async def collect_context(
        self,
        bot: Any,
        channel: Any,
        exclude_message_id: Optional[int] = None,
    ) -> str:
        if not self.enabled or len(self._bots) < 2:
            return ""
        if isinstance(channel, discord.DMChannel):
            return ""

        try:
            history = [message async for message in channel.history(limit=20)]
        except Exception as exc:
            logger.debug("[GROUP] Gagal membaca history channel: %s", exc)
            return ""
        if not history:
            return ""

        history.reverse()  # oldest -> newest
        last_self = -1
        self_id = int(getattr(bot.user, "id", 0) or 0) if bot.user else 0
        for index, message in enumerate(history):
            if self_id and int(getattr(message.author, "id", 0) or 0) == self_id:
                last_self = index

        recent = history[last_self + 1 :] if last_self >= 0 else history[-8:]
        lines: list[str] = []
        for message in recent:
            if exclude_message_id is not None and getattr(message, "id", None) == exclude_message_id:
                continue
            author_id = int(getattr(message.author, "id", 0) or 0)
            if self_id and author_id == self_id:
                continue
            content = (getattr(message, "content", "") or "").strip()
            if not content or content.startswith("!"):
                continue
            content = " ".join(content.split())[:350]
            content = self._replace_known_mentions(content)
            lines.append(f"{self.name_for_author(message.author)}: {content}")

        if not lines:
            return ""
        transcript = "\n".join(lines[-10:])
        if len(transcript) > 1600:
            transcript = transcript[-1600:]
        return (
            "[KONTEKS ADEGAN GRUP — ucapan/aksi user & karakter lain di channel sejak "
            "giliranmu terakhir. Kamu melihat dan mendengar semua ini; gunakan untuk "
            "reaksi natural, jangan mengulanginya mentah-mentah.]\n" + transcript
        )

    def _find_targets(
        self, source_bot: Any, text: str, visited: frozenset[str]
    ) -> list[Any]:
        targets: list[Any] = []

        mentioned_ids: list[str] = []
        for match in MENTION_RE.finditer(text):
            char_id = self._user_to_char.get(int(match.group(1)))
            if char_id and char_id not in mentioned_ids:
                mentioned_ids.append(char_id)
        for char_id in mentioned_ids:
            if char_id in visited or char_id == source_bot.char_id:
                continue
            target = self._bots.get(char_id)
            if target is not None and target not in targets:
                targets.append(target)

        for char_id, target in self._bots.items():
            if char_id == source_bot.char_id or char_id in visited:
                continue
            if target in targets:
                continue
            name = str(target.card.get("name") or "").strip()
            if not name:
                continue
            pattern = rf"(?<!\w){re.escape(name)}(?!\w)"
            if re.search(pattern, text, flags=re.IGNORECASE):
                targets.append(target)

        return targets[: max(0, self.max_targets)]

    def maybe_schedule_reactions(
        self,
        source_bot: Any,
        channel: Any,
        source_message: Any,
        reply_text: str,
        *,
        depth: int = 0,
        visited: Optional[frozenset[str]] = None,
    ) -> list[Any]:
        if not self.enabled or len(self._bots) < 2:
            return []
        if isinstance(channel, discord.DMChannel) or source_message is None:
            return []
        if depth >= self.max_depth or not (reply_text or "").strip():
            return []

        visited_set = frozenset(visited or ()) | {source_bot.char_id}
        targets = self._find_targets(source_bot, reply_text, visited_set)
        now = time.monotonic()
        scheduled: list[Any] = []
        for target in targets:
            target_user_id = int(getattr(target.user, "id", 0) or 0) if target.user else 0
            key = (int(getattr(channel, "id", 0) or 0), target_user_id or id(target))
            last = self._last_reaction.get(key)
            if last is not None and (now - last) < self.cooldown:
                continue
            self._last_reaction[key] = now
            scheduled.append(target)
            task = asyncio.create_task(
                self._run_reaction(
                    target,
                    source_bot,
                    channel,
                    source_message,
                    reply_text,
                    depth + 1,
                    visited_set,
                )
            )
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        return scheduled

    async def _run_reaction(
        self,
        target: Any,
        source_bot: Any,
        channel: Any,
        source_message: Any,
        source_text: str,
        depth: int,
        visited: frozenset[str],
    ) -> None:
        try:
            user_name, user_persona = load_user_persona(
                DEFAULT_USER_NAME, DEFAULT_USER_PERSONA
            )
            source_name = source_bot.card.get("name", "Karakter lain")
            snippet = " ".join((source_text or "").split())
            if len(snippet) > 900:
                snippet = snippet[:900] + "…"
            prompt = (
                f'[REAKSI KARAKTER LAIN: {source_name} baru saja berucap/beraksi di adegan '
                f'yang sama: "{snippet}". Tanggapi secara natural dan singkat sebagai '
                f"{target.card.get('name', 'karakter')}, selaraskan dengan adegan terkini. "
                "Jangan menulis dialog/aksi untuk karakter lain.]"
            )
            await target.kirim_dan_balas(
                source_message,
                prompt,
                user_name,
                user_persona,
                format_rp=True,
                group_depth=depth,
                group_visited=visited,
                notify_group=True,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("[GROUP] Reaksi %s gagal: %s", getattr(target, "char_id", "?"), exc)

    async def close(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
