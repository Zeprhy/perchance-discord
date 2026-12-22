from __future__ import annotations

import asyncio
import inspect
import logging
import random
import re
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Optional

import discord

from core.config import (
    DEFAULT_USER_NAME,
    DEFAULT_USER_PERSONA,
    GROUP_CHAIN_MAX_DEPTH,
    GROUP_MAX_TARGETS_PER_REPLY,
    GROUP_PROACTIVE_CHECK_INTERVAL,
    GROUP_PROACTIVE_COOLDOWN,
    GROUP_PROACTIVE_ENABLED,
    GROUP_PROACTIVE_IDLE_SECONDS,
    GROUP_PROACTIVE_MAX_PER_HOUR,
    GROUP_REACTION_COOLDOWN,
    GROUP_RP_ENABLED,
    PROACTIVE_PAIR_EVERY,
    SCENE_EVENT_CHANCE,
    SCENE_EVENTS_ENABLED,
)
from core.prompts import load_user_persona
from core.routing import LEADING_MENTION_RE, parse_command
from core.scene import SceneCoordinator, SceneEvent, SceneState, format_scene_context
from core.nudge_settings import (
    NudgeSettings,
    NudgeSettingsStore,
    apply_settings_to_coordinator,
)

logger = logging.getLogger(__name__)


def _redact_id(value: int) -> str:
    """Redact a Discord user ID to last 4 digits for logging."""
    return str(value)[-4:]


MENTION_RE = re.compile(r"<@!?(\d+)>")
MAX_SHARED_DIALOGUE = 20
MAX_DIALOGUE_TEXT_LEN = 500
PROACTIVE_PROMPT = (
    "[INISIATIF KARAKTER]\n"
    "Suasana channel sedang sepi dan belum ada yang memulai percakapan baru. "
    "Sebagai {name}, mulailah satu topik atau ajakan aktivitas yang natural dan "
    "masih nyambung dengan adegan terakhir. Boleh bertanya, menggoda, atau "
    "menceritakan hal kecil yang baru terjadi. Jangan mengulang pertanyaan yang "
    "sudah pernah ditanyakan, jangan menulis dialog/aksi untuk karakter lain, "
    "dan jangan menyebut bahwa kamu sedang memulai percakapan."
)

PROACTIVE_TEXT_PROMPT = (
    "[INISIATIF KARAKTER]\n"
    "Sebagai {name}, kirimkan pesan chat singkat dan natural kepada {user} yang "
    "masih nyambung dengan adegan terakhir. Jangan menulis dialog/aksi untuk "
    "karakter lain, dan biarkan ruang bagi {user} untuk membalas."
)

PROACTIVE_SOLO_PROMPT = (
    "[INISIATIF KARAKTER]\n"
    "Sebagai {name}, lakukan sesuatu sendirian yang natural dan masih nyambung "
    "dengan adegan terakhir (misalnya menatap langit, menurunkan buku, atau "
    "memutar musik). Jangan menulis dialog/aksi untuk karakter lain dan jangan "
    "meminta {user} untuk berpartisipasi langsung."
)

PROACTIVE_PAIR_PROMPT = (
    "[PERCAKAPAN KARAKTER]\n"
    "Sebagai {name}, bicara secara natural dengan {target} di adegan ini. Buka "
    "topik, tawarkan reaksi, atau lanjutkan percakapan yang sedang berlangsung. "
    "Jangan menulis dialog/aksi untuk {target}."
)

PROACTIVE_VARIANTS = ("invite", "text", "solo")


@dataclass(frozen=True)
class SharedDialogueEntry(Mapping[str, str]):
    """Satu baris dialog bersama yang immutable (aman dibagikan lintas task)."""

    speaker: str
    text: str
    char_id: str = ""

    def __getitem__(self, key: str) -> str:
        if key == "speaker":
            return self.speaker
        if key == "text":
            return self.text
        if key == "char_id":
            return self.char_id
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return iter(("speaker", "text", "char_id"))

    def __len__(self) -> int:
        return 3

    def as_dict(self) -> dict[str, str]:
        return {
            "speaker": self.speaker,
            "text": self.text,
            "char_id": self.char_id,
        }


class RPGroupCoordinator:
    """Koordinasi group RP lintas bot: konteks adegan + reaksi berantai terbatas."""

    # Word lists untuk trigger invocation classification (Priority 5).
    # Semua huruf kecil; digunakan di _classify_invocation.
    _TRIGGER_TOPIC_WORDS = frozenset({
        "menurutku", "menurutmu", "menurutnya", "menurut", "tentang",
        "mengenai", "pendapat", "pikiran", "dengan", "kata", "berkata",
        "bahwa", "tadi", "sudah", "pernah", "kemarin", "lalu", "suka",
        "cinta", "namanya", "sebut", "disebut", "bilang",
    })
    _TRIGGER_GREETING_WORDS = frozenset({"halo", "hai", "hey"})
    _TRIGGER_VOCATIVE_WORDS = frozenset({"mbak", "kak", "mas"})
    _TRIGGER_VOCATIVE_PREFIXES = ("mbak ", "kak ", "mas ")
    _TRIGGER_HONORIFIC_SUFFIXES = ("-san", "-sama", "-kun", "-chan")

    def __init__(
        self,
        *,
        enabled: Optional[bool] = None,
        max_depth: Optional[int] = None,
        max_targets: Optional[int] = None,
        cooldown: Optional[float] = None,
        proactive_enabled: Optional[bool] = None,
        proactive_idle_seconds: Optional[float] = None,
        proactive_cooldown: Optional[float] = None,
        proactive_max_per_hour: Optional[int] = None,
        proactive_check_interval: Optional[float] = None,
        clock: Optional[Any] = None,
        scene: Optional[SceneCoordinator] = None,
        rng: Optional[Any] = None,
        scene_events_enabled: Optional[bool] = None,
        scene_event_chance: Optional[float] = None,
        pair_every: Optional[int] = None,
        nudge_store: Optional[NudgeSettingsStore] = None,
    ) -> None:
        self.scene = scene or SceneCoordinator()
        self._rng = rng if rng is not None else random
        self.scene_events_enabled = (
            SCENE_EVENTS_ENABLED if scene_events_enabled is None else scene_events_enabled
        )
        self.scene_event_chance = (
            SCENE_EVENT_CHANCE if scene_event_chance is None else scene_event_chance
        )
        self.pair_every = PROACTIVE_PAIR_EVERY if pair_every is None else pair_every
        self._proactive_round = 0
        self._proactive_rounds: dict[str, int] = {}
        self._prompt_cursor = 0
        self.enabled = GROUP_RP_ENABLED if enabled is None else enabled
        self.max_depth = GROUP_CHAIN_MAX_DEPTH if max_depth is None else max_depth
        self.max_targets = (
            GROUP_MAX_TARGETS_PER_REPLY if max_targets is None else max_targets
        )
        self.cooldown = GROUP_REACTION_COOLDOWN if cooldown is None else cooldown
        self.proactive_enabled = (
            GROUP_PROACTIVE_ENABLED if proactive_enabled is None else proactive_enabled
        )
        self.proactive_idle_seconds = (
            GROUP_PROACTIVE_IDLE_SECONDS
            if proactive_idle_seconds is None
            else proactive_idle_seconds
        )
        self.proactive_cooldown = (
            GROUP_PROACTIVE_COOLDOWN
            if proactive_cooldown is None
            else proactive_cooldown
        )
        self.proactive_max_per_hour = (
            GROUP_PROACTIVE_MAX_PER_HOUR
            if proactive_max_per_hour is None
            else proactive_max_per_hour
        )
        self.proactive_check_interval = (
            GROUP_PROACTIVE_CHECK_INTERVAL
            if proactive_check_interval is None
            else proactive_check_interval
        )
        self._clock = clock or time.monotonic
        self._bots: dict[str, Any] = {}
        self._user_to_char: dict[int, str] = {}
        self._last_reaction: dict[tuple[int, int], float] = {}
        self._tasks: set[asyncio.Task[Any]] = set()
        self._last_activity: dict[int, float] = {}
        self._last_proactive: dict[int, float] = {}
        self._proactive_history: dict[int, list[float]] = {}
        self._last_user_message: dict[int, Any] = {}
        self._shared_dialogue: dict[Any, list[SharedDialogueEntry]] = {}
        self._pair_visited: dict[Any, dict[frozenset[str], int]] = {}
        self._proactive_cursor = 0
        self._proactive_task: Optional[asyncio.Task[Any]] = None
        self.nudge_store = nudge_store
        self._global_proactive_enabled = bool(GROUP_PROACTIVE_ENABLED)
        self._in_flight: dict[int, float] = {}
        self._completed: dict[int, float] = {}
        self._route_lock: asyncio.Lock = asyncio.Lock()

    @staticmethod
    def _channel_id(channel: Any) -> Any:
        return getattr(channel, "id", channel)

    def scene_context(self, channel: Any) -> str:
        if channel is None:
            return ""
        return self.scene.context(self._channel_id(channel))

    def set_scene(
        self,
        channel: Any,
        *,
        location: Optional[str] = None,
        time_of_day: Optional[str] = None,
        atmosphere: Optional[str] = None,
    ) -> SceneState:
        return self.scene.set_scene(
            self._channel_id(channel),
            location=location,
            time_of_day=time_of_day,
            atmosphere=atmosphere,
        )

    def push_scene_event(
        self, channel: Any, description: str, kind: str = "ambient"
    ) -> Optional[SceneEvent]:
        return self.scene.push_event(self._channel_id(channel), description, kind)

    def trigger_random_scene_event(
        self, channel: Any, rng: Any = None
    ) -> SceneEvent:
        return self.scene.trigger_random_event(self._channel_id(channel), rng)

    @classmethod
    def _history_key(cls, channel: Any) -> Any:
        raw = cls._channel_id(channel)
        try:
            return int(raw)
        except (TypeError, ValueError):
            return raw

    def record_shared_dialogue(
        self, channel: Any, speaker: str, text: str, char_id: str = ""
    ) -> Optional[SharedDialogueEntry]:
        """Catat satu baris dialog karakter di riwayat bersama per channel."""
        if channel is None:
            return None
        clean_text = " ".join(str(text or "").split())[:MAX_DIALOGUE_TEXT_LEN]
        clean_speaker = " ".join(str(speaker or "").split()) or "Karakter"
        if not clean_text:
            return None
        entry = SharedDialogueEntry(
            speaker=clean_speaker,
            text=clean_text,
            char_id=str(char_id or ""),
        )
        key = self._history_key(channel)
        entries = self._shared_dialogue.setdefault(key, [])
        if entries and entries[-1] == entry:
            return entries[-1]
        entries.append(entry)
        if len(entries) > MAX_SHARED_DIALOGUE:
            del entries[: -MAX_SHARED_DIALOGUE]
        return entry

    def shared_dialogue_history(
        self, channel: Any
    ) -> tuple[SharedDialogueEntry, ...]:
        """Snapshot immutable riwayat dialog bersama untuk channel."""
        entries = self._shared_dialogue.get(self._history_key(channel), ())
        return tuple(entries)

    def format_shared_dialogue_history(self, channel: Any) -> str:
        """Blok prompt [RIWAYAT DIALOG BERSAMA]; kosong bila belum ada dialog."""
        entries = self.shared_dialogue_history(channel)
        if not entries:
            return ""
        lines = ["[RIWAYAT DIALOG BERSAMA]"]
        lines.extend(
            f"- {entry['speaker']} ({entry['char_id']}): {entry['text'][:350]}"
            for entry in entries[-10:]
        )
        text = "\n".join(lines)
        return text[-1600:]

    def note_active_character(self, channel: Any, char_id: str) -> None:
        if channel is None or not char_id:
            return
        self.scene.add_active(self._channel_id(channel), char_id)

    def note_inactive_character(self, channel: Any, char_id: str) -> None:
        """Tandai karakter tidak aktif lagi di scene tanpa menghapus scene."""
        if channel is None or not char_id:
            return
        remove_active = getattr(self.scene, "remove_active", None)
        if callable(remove_active):
            remove_active(self._channel_id(channel), char_id)
            return
        scene = self.scene.get(self._channel_id(channel))
        scene.active_characters = [
            item for item in scene.active_characters if item != char_id
        ]

    def apply_nudge_settings(
        self,
        channel_id: Any,
        settings: Optional[NudgeSettings] = None,
        global_proactive_enabled: Optional[bool] = None,
    ) -> None:
        """Terapkan pengaturan Nudge per-channel ke coordinator (tanpa loop baru).

        ``settings`` boleh berupa snapshot (mis. hasil GUI yang baru disimpan)
        sehingga perubahan langsung berlaku tanpa menunggu store dibaca ulang.
        Bila tidak diberikan, override per-channel dibaca dari ``nudge_store``
        dan fallback ke default .env.

        Global .env (GROUP_PROACTIVE_ENABLED=false) adalah master switch:
        memaksa proactive_enabled = False meskipun per-channel GUI on.
        """
        if settings is None:
            if self.nudge_store is None:
                return
            settings = self.nudge_store.get(channel_id)
        if settings is None:
            return

        apply_settings_to_coordinator(settings, self)
        if global_proactive_enabled is None:
            global_proactive_enabled = self._global_proactive_enabled
        if global_proactive_enabled is False:
            self.proactive_enabled = False

    def register(self, bot: Any) -> None:
        self._bots[bot.char_id] = bot

    def registered_characters(self) -> dict[str, str]:
        """Peta char_id -> nama karakter yang terdaftar di koordinator."""
        return {
            char_id: str(bot.card.get("name") or char_id)
            for char_id, bot in sorted(self._bots.items())
        }

    def get_bot(self, char_id: str) -> Any:
        """Ambil bot terdaftar berdasarkan char_id (None bila tidak ada)."""
        found = char_id in self._bots
        logger.debug(
            "[REGISTRY] char_id=%s found=%s",
            char_id,
            "yes" if found else "not found",
        )
        return self._bots.get(char_id)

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
            logger.debug(
                "[BIND_USER] bot=%s char_id=%s user_id=%s",
                bot.card.get("name", bot.char_id),
                bot.char_id,
                _redact_id(bot.user.id),
            )

    def note_activity(
        self, channel: Any, message: Any = None, char_id: Optional[str] = None
    ) -> bool:
        """Catat aktivitas hanya untuk pesan RP genuine (bukan command).

        Bila ``char_id`` diberikan, karakter tersebut juga ditandai aktif di
        scene channel. Command seperti ``!scene``/``!nudge`` tidak menggeser
        ambang idle dan tidak membuat karakter aktif.
        """
        if channel is None:
            return False
        content = getattr(message, "content", "") if message is not None else ""
        if message is not None and parse_command(content or "") is not None:
            return False
        raw_id = self._channel_id(channel)
        try:
            channel_id = int(raw_id)
        except (TypeError, ValueError):
            channel_id = raw_id
        if not channel_id:
            return False
        self._last_activity[channel_id] = self._clock()
        if message is not None:
            self._last_user_message[channel_id] = message
        if char_id:
            self.note_active_character(channel, char_id)
        return True

    def start_proactive(self) -> None:
        """Jalankan loop inisiatif bila diaktifkan (idempoten).

        Bila ada Nudge store, loop tetap dijalankan selama global .env tidak
        memblokir. Gating per-channel dilakukan di ``maybe_proactive`` agar
        channel yang semula off bisa dinyalakan lewat GUI tanpa restart.
        """
        if not self.enabled or len(self._bots) < 1:
            return
        if self.nudge_store is None:
            if not self.proactive_enabled:
                return
        elif self._global_proactive_enabled is False:
            return
        if self._proactive_task is not None and not self._proactive_task.done():
            return
        self._proactive_task = asyncio.create_task(self._proactive_loop())

    async def _proactive_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(max(1.0, self.proactive_check_interval))
                try:
                    await self.maybe_proactive()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.warning("[PROACTIVE] Loop gagal: %s", exc)
        except asyncio.CancelledError:
            raise

    def _eligible_proactive_channel(self, now: float) -> Optional[int]:
        for channel_id, last_activity in sorted(
            self._last_activity.items(), key=lambda item: item[1]
        ):
            # Terapkan pengaturan Nudge per-channel (GUI override .env) sebelum
            # cek ambang idle, cooldown, dan kuota per jam. Global .env=false
            # adalah master switch: memaksa semua channel off.
            self.apply_nudge_settings(
                channel_id, global_proactive_enabled=self._global_proactive_enabled
            )
            if not self.proactive_enabled:
                continue
            if now - last_activity < self.proactive_idle_seconds:
                continue
            last_proactive = self._last_proactive.get(channel_id)
            if (
                last_proactive is not None
                and now - last_proactive < self.proactive_cooldown
            ):
                continue
            history = [
                stamp
                for stamp in self._proactive_history.get(channel_id, [])
                if now - stamp < 3600
            ]
            self._proactive_history[channel_id] = history
            if len(history) >= self.proactive_max_per_hour:
                continue
            message = self._last_user_message.get(channel_id)
            channel = getattr(message, "channel", None)
            if channel is None:
                continue
            is_multi = len(self._bots) > 1
            if isinstance(channel, discord.DMChannel) and is_multi:
                continue
            if getattr(channel, "guild", None) is None and is_multi:
                continue
            # Scene participation: bila scene memiliki daftar karakter aktif,
            # hanya karakter yang terdaftar di daftar itu yang boleh dipilih.
            if not self._ready_bots(channel_id):
                continue
            return channel_id
        return None

    def _ready_bots(self, channel_id: Any = None) -> list[Any]:
        """Bot siap; bila scene channel punya active_characters, filter ke itu."""
        ready = [
            self._bots[char_id]
            for char_id in sorted(self._bots)
            if getattr(self._bots[char_id], "user", None) is not None
        ]
        if channel_id is None:
            return ready
        scene = self.scene.get(channel_id)
        if not scene.active_characters:
            return ready
        active_ids = {c for c in scene.active_characters if c in self._bots}
        return [bot for bot in ready if bot.char_id in active_ids]

    def _pick_proactive_bot(self, channel_id: Any = None) -> Optional[Any]:
        ready = self._ready_bots(channel_id)
        if not ready:
            return None
        bot = ready[self._proactive_cursor % len(ready)]
        self._proactive_cursor += 1
        return bot

    def _scene_active_char_ids(self, channel_id: Any) -> list[str]:
        """ID karakter terdaftar yang tercatat sebagai aktif dalam adegan channel."""
        scene = self.scene.get(channel_id)
        return [c for c in scene.active_characters if c in self._bots]

    def _scene_has_pair(self, channel_id: Any) -> bool:
        """True bila adegan channel mencakup >= 2 karakter terdaftar yang aktif."""
        return len(self._scene_active_char_ids(channel_id)) >= 2

    def _scene_active_bots(self, channel_id: Any, ready: list[Any]) -> list[Any]:
        """Bot siap yang aktif dalam adegan, urutan menurut ready (terurut char_id)."""
        active_ids = set(self._scene_active_char_ids(channel_id))
        return [bot for bot in ready if bot.char_id in active_ids]

    def _settings_for_channel(self, channel_id: Any) -> Optional[NudgeSettings]:
        """Snapshot pengaturan Nudge channel, atau None bila tanpa store."""
        if self.nudge_store is None:
            return None
        try:
            return self.nudge_store.get(channel_id)
        except Exception as exc:  # pragma: no cover - defensif terhadap store rusak
            logger.warning("[NUDGE] Gagal membaca settings channel %s: %s", channel_id, exc)
            return None

    def _channel_proactive_enabled(self, channel_id: Any) -> bool:
        """Cek gate Nudge efektif untuk satu channel (global AND per-channel)."""
        if self._global_proactive_enabled is False:
            return False
        if self.nudge_store is None:
            return bool(self.proactive_enabled)
        settings = self._settings_for_channel(channel_id)
        if settings is None:
            return bool(self.proactive_enabled)
        return bool(settings.enabled)

    def resolve_primary_addressee(
        self, message: Any, receiving_bot: Any
    ) -> Optional[str]:
        """Tentukan primary addressee dari pesan Discord.

        Prioritas deterministik:
        1. Discord mention tepat satu CharacterBot -> char_id bot tersebut.
        2. Reply-to pesan yang ditulis oleh CharacterBot -> char_id penulis.
        3. DM channel -> char_id receiving_bot.
        4. Nama karakter sebagai direct address di awal teks -> char_id karakter.
        5. Hybrid text trigger (anywhere in text, invocation classification) -> char_id karakter.
        6. Tidak ada addressee yang jelas -> None.
        """
        # Priority 1: Discord mention tepat satu CharacterBot
        bot_mentions: list[str] = []
        for mention in getattr(message, "mentions", []) or []:
            mention_id = getattr(mention, "id", None)
            if mention_id is not None:
                char_id = self._user_to_char.get(int(mention_id))
                if (
                    char_id
                    and char_id in self._bots
                    and char_id not in bot_mentions
                ):
                    bot_mentions.append(char_id)
                logger.debug(
                    "[MENTION_LOOKUP] mention_id=%s user_to_char=%s status=%s",
                    str(mention_id)[-4:] if mention_id else "none",
                    char_id or "none",
                    "found" if char_id else "not found",
                )

        if len(bot_mentions) == 1:
            char_id_result = bot_mentions[0]
            logger.debug(
                "[RESOLVER] priority=1 char_id=%s reason=none",
                char_id_result,
            )
            return char_id_result
        if len(bot_mentions) > 1:
            logger.debug(
                "[RESOLVER] priority=none char_id=none reason=ambiguous",
            )
            return None  # ambiguous

        # Priority 2: Reply-to pesan yang ditulis oleh CharacterBot
        ref_msg = getattr(message, "reference", None)
        if ref_msg is not None:
            resolved = getattr(ref_msg, "resolved", None)
            if resolved is not None:
                ref_author = getattr(resolved, "author", None)
                if getattr(ref_author, "bot", False):
                    ref_author_id = getattr(ref_author, "id", None)
                    if ref_author_id is not None:
                        char_id = self._user_to_char.get(int(ref_author_id))
                        if char_id and char_id in self._bots:
                            logger.debug(
                                "[RESOLVER] priority=2 char_id=%s reason=none",
                                char_id,
                            )
                            return char_id

        # Priority 3: DM channel (tidak ada guild) -> receiving_bot
        channel = getattr(message, "channel", None)
        if getattr(channel, "guild", None) is None:
            char_id_result = receiving_bot.char_id
            logger.debug(
                "[RESOLVER] priority=3 char_id=%s reason=none",
                char_id_result,
            )
            return char_id_result

        # Priority 4: Nama karakter atau char_id sebagai direct address di awal teks
        content = getattr(message, "content", "") or ""
        text = LEADING_MENTION_RE.sub("", content).strip()
        if text:
            matched: list[str] = []
            for char_id, bot in self._bots.items():
                candidates = [char_id]
                card_name = str(bot.card.get("name", "")).strip()
                if card_name:
                    candidates.append(card_name)
                for cand in candidates:
                    if not cand:
                        continue
                    pattern = rf"^(?<!\w){re.escape(cand)}(?!\w)"
                    if re.match(pattern, text, flags=re.IGNORECASE):
                        matched.append(char_id)
                        break
            if len(matched) == 1:
                logger.debug(
                    "[RESOLVER] priority=4 char_id=%s reason=none",
                    matched[0],
                )
                return matched[0]
            if len(matched) > 1:
                logger.debug(
                    "[RESOLVER] priority=none char_id=none reason=ambiguous",
                )
                return None  # ambiguous

        # Priority 5: Hybrid text trigger (anywhere in text, with invocation classification).
        # Konservatif: hanya hasil classification "invocation" yang valid.
        # - 0 match atau semua match "topic"/"ambiguous" → None.
        # - Lebih dari 1 bot ber-klasifikasi invocation → ambiguous → None (tidak auto-fallback).
        # - 1 bot invocation tetapi ada bot lain klasifikasi "ambiguous" → None (bukti tidak cukup).
        # - 1 bot invocation dan sisanya "topic" → return char_id.
        # Direct address di awal teks (Priority 4) tetap menang sebelum Priority 5.
        if text:
            classification_per_bot: dict[str, str] = {}
            for char_id, bot in self._bots.items():
                cocok = getattr(bot, "cocok_trigger_nama", None)
                if not callable(cocok) or not cocok(text):
                    continue
                best = "ambiguous"
                for name in getattr(bot, "trigger_names", []) or []:
                    pola = rf"(?<!\w){re.escape(name)}(?!\w)"
                    for m in re.finditer(pola, text, flags=re.IGNORECASE):
                        cls = self._classify_invocation(trigger_name=name, match=m, text=text)
                        if cls == "invocation":
                            best = "invocation"
                            break  # invocation cukup; tidak perlu cek trigger lain milik bot ini
                        if cls == "topic":
                            best = "topic"  # topik: tetap lanjut cek trigger lain untuk invokasi
                        # "ambiguous": biarkan best apa adanya
                    if best == "invocation":
                        break
                classification_per_bot[char_id] = best

            invocation_bots = [
                cid for cid, cls in classification_per_bot.items() if cls == "invocation"
            ]
            ambiguous_bots = [
                cid for cid, cls in classification_per_bot.items() if cls == "ambiguous"
            ]

            if len(invocation_bots) == 1 and not ambiguous_bots:
                logger.debug(
                    "[RESOLVER] priority=5 char_id=%s reason=trigger_invocation",
                    invocation_bots[0],
                )
                return invocation_bots[0]

            logger.debug(
                "[RESOLVER] priority=none char_id=none reason=ambiguous_trigger",
            )
            return None  # ambiguous / tidak ada invokasi valid

        # Priority 6: Tidak ada addressee yang jelas
        logger.debug(
            "[RESOLVER] priority=none char_id=none reason=no_addressee",
        )
        return None

    def _classify_invocation(
        self,
        trigger_name: str,
        match: re.Match[str],
        text: str,
    ) -> str:
        """Klasifikasi satu match trigger: 'invocation', 'topic', atau 'ambiguous'.

        Konservatif: pola topik (kata sebelum trigger) didahulukan dan tidak pernah
        dianggap invocation meski berbentuk vocative/honorific. Posisi index 0 BUKAN
        invokasi otomatis (direct address di awal teks adalah wewenang Priority 4).

        Returns:
            "invocation" - trigger adalah panggilan eksplisit ke karakter.
            "topic" - trigger adalah penyebutan sebagai topik/konteks.
            "ambiguous" - tidak cukup bukti untuk diidentifikasi sebagai invocation.
        """
        text_depan = text[: match.start()]
        text_belakang_raw = text[match.end():]

        # Kata terakhir sebelum trigger, dibersihkan tanda baca.
        preceding_words = re.findall(r"[A-Za-z]+", text_depan)
        preceding = preceding_words[-1].lower() if preceding_words else ""

        # 1. Topic exclusion — sinyal terkuat, didahulukan.
        if preceding in self._TRIGGER_TOPIC_WORDS:
            return "topic"

        # 2. Greeting tepat sebelum trigger → invocation.
        if preceding in self._TRIGGER_GREETING_WORDS:
            return "invocation"

        # 3. Vocative tepat sebelum trigger → invocation.
        if preceding in self._TRIGGER_VOCATIVE_WORDS:
            return "invocation"

        # 4. Trigger itu sendiri bentuk vocative (mis. "mbak rena") → invocation.
        if trigger_name.lower().startswith(self._TRIGGER_VOCATIVE_PREFIXES):
            return "invocation"

        # 5. Honorific tepat setelah trigger (mis. trigger "rena" cocok pada "Rena-san").
        if text_belakang_raw.lower().startswith(self._TRIGGER_HONORIFIC_SUFFIXES):
            return "invocation"

        # 6. Tidak cukup bukti → ambiguous. (Index 0 bukan otomatis invocation.)
        return "ambiguous"

    async def claim_message(self, message_id: int) -> bool:
        """Claim atomic message ID untuk routing.

        Mengembalikan True jika ID baru dan claim berhasil; False jika duplikat.
        Hanya satu claim yang berhasil per message ID.
        """
        async with self._route_lock:
            if message_id in self._in_flight or message_id in self._completed:
                return False
            self._in_flight[message_id] = self._clock()
            return True

    async def release_message(self, message_id: int, success: bool = True) -> None:
        """Lepas claim message ID setelah generation selesai atau gagal.

        Jika success True, pindahkan ke _completed (dengan TTL + bounded cache).
        Jika success False, hapus dari _in_flight (boleh diclaim ulang setelah TTL).
        """
        async with self._route_lock:
            if message_id not in self._in_flight:
                return
            self._in_flight.pop(message_id, None)
            if success:
                self._completed[message_id] = self._clock()
                self._evict_completed()

    def _evict_completed(self) -> None:
        """Batasi ukuran _completed dan hapus entri yang sudah lewat TTL."""
        now = self._clock()
        ttl = 300.0
        max_entries = 1000
        expired = [
            mid
            for mid, stamp in self._completed.items()
            if now - stamp > ttl
        ]
        for mid in expired:
            self._completed.pop(mid, None)
        if len(self._completed) > max_entries:
            sorted_items = sorted(
                self._completed.items(), key=lambda item: item[1]
            )
            for mid, _ in sorted_items[: len(self._completed) - max_entries]:
                self._completed.pop(mid, None)

    async def route_reactive(
        self, message: Any, receiving_bot: Any
    ) -> Optional[str]:
        """Satu pemilik tunggal untuk reactive routing.

        Melakukan claim message ID (sekali), activity tracking (sekali),
        resolusi primary addressee, dan delegasi generation ke
        CharacterBot terpilih via kirim_dan_balas().

        Jika Seika menerima event terlebih dahulu tetapi Rena adalah
        addressee, Rena yang menjalankan kirim_dan_balas(); Seika tidak.
        """
        message_id = getattr(message, "id", None)
        claimed = False
        if message_id is not None:
            claimed = await self.claim_message(message_id)
            if not claimed:
                return None

        try:
            # Activity tracking sekali per message (dikelola coordinator,
            # bukan per-bot). note_activity memfilter command secara internal.
            note_activity = getattr(self, "note_activity", None)
            if callable(note_activity):
                note_activity(
                    getattr(message, "channel", None), message
                )

            # Resolve primary addressee
            char_id = self.resolve_primary_addressee(message, receiving_bot)
            if char_id is None:
                return None

            # Ambil bot target dan delegasi generation
            bot = self.get_bot(char_id)
            if bot is None:
                return None

            # Ekstrak prompt text: hapus mention penerima dari konten
            content = getattr(message, "content", "") or ""
            bot_user_id = getattr(getattr(receiving_bot, "user", None), "id", None)
            if bot_user_id is not None:
                text = re.sub(
                    r"[ \t]{2,}",
                    " ",
                    re.sub(rf"<@!?{bot_user_id}>", "", content),
                ).strip()
            else:
                text = content.strip()

            user_name, user_persona = load_user_persona(
                DEFAULT_USER_NAME, DEFAULT_USER_PERSONA
            )

            reply = await bot.kirim_dan_balas(
                message, text, user_name, user_persona, format_rp=True
            )
            return reply
        finally:
            if message_id is not None and claimed:
                await self.release_message(message_id, success=True)

    def _allowed_variants(self, settings: Optional[NudgeSettings]) -> tuple[str, ...]:
        """Varian inisiatif yang diizinkan oleh toggle interaction behavior."""
        if settings is None:
            return PROACTIVE_VARIANTS
        variants: list[str] = []
        if settings.allow_character_to_user:
            variants.extend(("invite", "text"))
        if settings.allow_solo_activity:
            variants.append("solo")
        return tuple(variants)

    async def maybe_proactive(self, now: Optional[float] = None) -> Optional[Any]:
        """Pilih satu karakter untuk memulai topik bila channel sudah sepi."""
        if not self.enabled or len(self._bots) < 1:
            return None
        self._tasks = {task for task in self._tasks if not task.done()}
        if self._tasks:
            return None
        current = self._clock() if now is None else now
        channel_id = self._eligible_proactive_channel(current)
        if channel_id is None:
            return None

        settings = self._settings_for_channel(channel_id)
        if settings is not None:
            self.apply_nudge_settings(
                channel_id,
                settings,
                global_proactive_enabled=self._global_proactive_enabled,
            )
        if not self.proactive_enabled:
            return None

        # Talkativeness probability gate: menentukan apakah inisiatif terjadi
        # di siklus yang layak. Tidak melewati ambang idle, cooldown, dan
        # hourly limit (dicek di _eligible_proactive_channel).
        if self.nudge_store is not None:
            probability = self.nudge_store.initiative_probability(channel_id)
            if self._rng.random() > probability:
                return None

        message = self._last_user_message.get(channel_id)
        channel = getattr(message, "channel", None)
        if message is None or channel is None:
            return None
        ready = self._ready_bots(channel_id)
        target = self._pick_proactive_bot(channel_id)
        if target is None or not ready:
            return None

        # Tentukan aksi sebelum mengubah state agar penolakan gating tidak
        # menggeser cooldown/kuota/round.
        key = str(channel_id)
        next_round = self._proactive_rounds.get(key, 0) + 1
        pair_every = (
            (PROACTIVE_PAIR_EVERY if settings.allow_character_to_character else None)
            if settings is not None
            else self.pair_every
        )
        use_pair = bool(
            len(ready) >= 2
            and pair_every
            and next_round % pair_every == 0
        )
        pair_source = target
        pair_target = None
        if use_pair:
            scene_active = self._scene_active_bots(channel_id, ready)
            if len(scene_active) >= 2:
                pair_source = scene_active[0]
                candidates = scene_active[1:]
            else:
                candidates = [bot for bot in ready if bot is not pair_source]
            if not candidates:
                use_pair = False
            else:
                visited = self._pair_visited.get(self._history_key(channel_id), {})

                def _recently_visited(candidate: Any) -> bool:
                    pair_key = frozenset(
                        {pair_source.char_id, candidate.char_id}
                    )
                    last_round = visited.get(pair_key)
                    # Guard repetisi: pasangan yang baru dipakai pada ronde
                    # sebelumnya dilewati selama ada kandidat lain. Bila tidak
                    # ada alternatif (mis. hanya 2 karakter), pasangan yang
                    # sama tetap boleh bicara lagi setelah ronde bergerak.
                    return last_round is not None and last_round >= next_round - 1

                allowed = [bot for bot in candidates if not _recently_visited(bot)]
                pair_target = allowed[0] if allowed else candidates[0]

        variants = () if use_pair else self._allowed_variants(settings)
        if not use_pair and not variants:
            return None

        # Commit state setelah aksi valid ditentukan.
        self._last_proactive[channel_id] = current
        self._proactive_history.setdefault(channel_id, []).append(current)
        self._proactive_rounds[key] = next_round
        self._proactive_round = max(self._proactive_round, next_round)

        scene_events_enabled = (
            bool(settings.allow_random_scene_events)
            if settings is not None
            else self.scene_events_enabled
        )
        # Roll event adegan acak bila diaktifkan.
        if scene_events_enabled:
            self.scene.maybe_random_event(
                channel_id,
                rng=self._rng,
                chance=self.scene_event_chance,
                enabled=True,
            )

        scene_ctx = format_scene_context(self.scene.get(channel_id))

        if use_pair and pair_target is not None:
            task = asyncio.create_task(
                self._run_pair_conversation(
                    pair_source, pair_target, channel, message, scene_ctx=scene_ctx
                )
            )
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
            return pair_source

        variant = variants[self._prompt_cursor % len(variants)]
        self._prompt_cursor += 1
        task = asyncio.create_task(
            self._run_initiative(
                target, channel, message, variant=variant, scene_ctx=scene_ctx
            )
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return target

    async def _call_generate_initiative(
        self,
        bot: Any,
        channel: Any,
        message: Any,
        user_name: str,
        user_persona: str,
        prompt: str,
        *,
        recipient_char: Any = None,
    ) -> Any:
        """Panggil generate_initiative; teruskan recipient_char hanya bila didukung."""
        generator = getattr(bot, "generate_initiative")
        if recipient_char is not None:
            try:
                parameters = inspect.signature(generator).parameters
            except (TypeError, ValueError):
                parameters = {}
            accepts_recipient = "recipient_char" in parameters or any(
                parameter.kind == inspect.Parameter.VAR_KEYWORD
                for parameter in parameters.values()
            )
            if accepts_recipient:
                return await generator(
                    channel,
                    message,
                    user_name,
                    user_persona,
                    prompt,
                    recipient_char=recipient_char,
                )
        return await generator(channel, message, user_name, user_persona, prompt)

    async def _run_initiative(
        self, target: Any, channel: Any, message: Any, variant: str = "invite",
        scene_ctx: str = "",
    ) -> None:
        # Bila Nudge dimatikan setelah task dijadwalkan, jangan kirim inisiatif.
        if not self._channel_proactive_enabled(self._channel_id(channel)):
            return
        try:
            user_name, user_persona = load_user_persona(
                DEFAULT_USER_NAME, DEFAULT_USER_PERSONA
            )
            prompt = self._initiative_prompt(variant, target)
            if scene_ctx:
                prompt = f"{prompt}\n\n{scene_ctx}"
            await self._call_generate_initiative(
                target, channel, message, user_name, user_persona, prompt
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "[PROACTIVE] %s gagal: %s", getattr(target, "char_id", "?"), exc
            )

    async def _run_pair_conversation(
        self, source: Any, target: Any, channel: Any, message: Any,
        scene_ctx: str = "",
    ) -> None:
        """Percakapan pasangan karakter via pipeline khusus (bukan kirim_dan_balas)."""
        if not self._channel_proactive_enabled(self._channel_id(channel)):
            return
        source_id = getattr(source, "char_id", "")
        target_id = getattr(target, "char_id", "")
        if not source_id or not target_id or source_id == target_id:
            return
        try:
            user_name, user_persona = load_user_persona(
                DEFAULT_USER_NAME, DEFAULT_USER_PERSONA
            )
            source_name = str(source.card.get("name", "karakter"))
            target_name = str(target.card.get("name", "karakter"))
            channel_id = self._history_key(channel)
            pair_key = frozenset({source_id, target_id})
            self._pair_visited.setdefault(channel_id, {})[pair_key] = (
                self._proactive_rounds.get(str(channel_id), self._proactive_round)
            )
            pair_prompt = PROACTIVE_PAIR_PROMPT.format(
                name=source_name, target=target_name, user=user_name
            )
            if scene_ctx:
                pair_prompt = f"{pair_prompt}\n\n{scene_ctx}"
            reply = await self._call_generate_initiative(
                source,
                channel,
                message,
                user_name,
                user_persona,
                pair_prompt,
                recipient_char=target,
            )
            if not reply:
                return
            # Karakter sumber baru benar-benar berpartisipasi setelah dialognya
            # dihasilkan; registrasi aktif tidak lagi dilakukan di on_message.
            self.note_active_character(channel, source_id)
            self.record_shared_dialogue(channel, source_name, str(reply), source_id)
            shared_history = self.shared_dialogue_history(channel)
            sent = None
            last_replies = getattr(source, "_last_reply_messages", None)
            if isinstance(last_replies, dict):
                sent = last_replies.get(getattr(channel, "id", 0))
            if sent is None:
                sent = message
            reaction_prompt = (
                f'[REAKSI KARAKTER LAIN: {source_name} baru saja berkata di adegan yang sama: '
                f'"{reply}". Tanggapi secara natural dan singkat sebagai {target_name}, '
                "selaraskan dengan adegan terkini. Jangan menulis dialog/aksi untuk karakter lain.]"
            )
            if scene_ctx:
                reaction_prompt = f"{reaction_prompt}\n\n{scene_ctx}"
            group_visited = frozenset({source_id})
            responder = getattr(target, "generate_pair_reply", None)
            if callable(responder):
                pair_kwargs: dict[str, Any] = {
                    "channel": channel,
                    # Referensi reply Discord harus menunjuk pesan karakter
                    # sumber (bukan pesan user) agar balasan target tersambung.
                    "message": sent,
                    "source_bot": source,
                    "source_text": str(reply),
                    "user_name": user_name,
                    "user_persona": user_persona,
                    "prompt": reaction_prompt,
                    "scene_context": scene_ctx,
                    "shared_history": shared_history,
                    "group_depth": 1,
                    "group_visited": group_visited,
                }
                try:
                    parameters = inspect.signature(responder).parameters
                except (TypeError, ValueError):
                    parameters = {}
                accepts_fallback = "fallback_message" in parameters or any(
                    parameter.kind == inspect.Parameter.VAR_KEYWORD
                    for parameter in parameters.values()
                )
                if accepts_fallback:
                    pair_kwargs["fallback_message"] = message
                target_reply = await responder(**pair_kwargs)
                if target_reply:
                    self.note_active_character(channel, target_id)
            else:
                # Fallback kompatibilitas untuk bot/fake lama tanpa pipeline baru.
                await target.kirim_dan_balas(
                    sent,
                    reaction_prompt,
                    user_name,
                    user_persona,
                    format_rp=True,
                    group_depth=1,
                    group_visited=group_visited,
                    notify_group=True,
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "[PROACTIVE] Percakapan %s <-> %s gagal: %s",
                getattr(source, "char_id", "?"),
                getattr(target, "char_id", "?"),
                exc,
            )

    def _initiative_prompt(self, variant: str, target: Any) -> str:
        name = str(target.card.get("name", "karakter"))
        user = DEFAULT_USER_NAME
        if variant == "text":
            return PROACTIVE_TEXT_PROMPT.format(name=name, user=user)
        if variant == "solo":
            return PROACTIVE_SOLO_PROMPT.format(name=name, user=user)
        return PROACTIVE_PROMPT.format(name=name, user=user)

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
        has_mention = bool(mentioned_ids)
        for char_id in mentioned_ids:
            if char_id in visited or char_id == source_bot.char_id:
                continue
            target = self._bots.get(char_id)
            if target is not None and target not in targets:
                targets.append(target)

        # Jika sudah ada mention yang cocok, jangan tambahkan target dari
        # nama karakter dalam teks (hindari semua nama jadi target secara buta).
        if not has_mention:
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
        if self._proactive_task is not None:
            self._proactive_task.cancel()
            self._proactive_task = None
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
