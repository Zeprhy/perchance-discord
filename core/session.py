from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

import httpx

from core.bridge_client import PerchanceBridgeClient
from core.card import (
    card_hash as hitung_card_hash,
    ganti_placeholder,
    siapkan_semua_lore,
    susun_instruction,
)
from core.config import (
    CHAT_SETTINGS,
    CHAT_SETTINGS_VERSION,
    CHAT_TITLE_PREFIX,
    ENERGY_DECAY_PER_TURN,
    SLEEP_ENERGY_RESTORE,
)
from core.continuity import check_scene_continuity
from core.emotion import EmotionEvent, apply_event
from core.memory import format_memory_context, summarize_memory_text
from core.prompts import (
    load_character_prompt,
    load_global_system_prompt,
    merge_character_prompt,
    merge_rules,
)
from core.rpg_state import (
    build_roleplay_context,
    clamp_affinity,
    clamp_energy,
    clamp_jealousy,
    clamp_trust,
    default_gameplay_state,
    normalize_gameplay_state,
    normalize_mood,
    normalize_text,
    normalize_world_state,
)
from core.state import StateStore

logger = logging.getLogger(__name__)


class CharacterSession:
    """Mengelola pasangan karakter + chat remote untuk satu karakter Discord."""

    def __init__(
        self,
        char_id: str,
        card: dict[str, Any],
        bridge: PerchanceBridgeClient,
        state_path,
    ) -> None:
        self.char_id = char_id
        self.card = card
        self.bridge = bridge
        self.state_store = StateStore(state_path)
        self.state = self.state_store.load()
        self.state.update(normalize_gameplay_state(self.state))
        self._lock = asyncio.Lock()

    @property
    def chat_id(self) -> Optional[str]:
        return self.state.get("chat_id")

    @property
    def remote_char_id(self) -> Optional[str]:
        return self.state.get("remote_char_id")

    def _save(self) -> None:
        self.state_store.save(self.state)

    @property
    def gameplay_state(self) -> dict[str, Any]:
        return normalize_gameplay_state(self.state)

    @property
    def affinity(self) -> int:
        return clamp_affinity(self.state.get("affinity", 0))

    @property
    def world_state(self) -> dict[str, str]:
        return normalize_world_state(self.state.get("world_state"))

    @property
    def mood(self) -> str:
        return normalize_mood(self.state.get("mood"))

    @property
    def energy(self) -> int:
        return clamp_energy(self.state.get("energy"))

    @property
    def trust(self) -> int:
        return clamp_trust(self.state.get("trust"))

    @property
    def jealousy(self) -> int:
        return clamp_jealousy(self.state.get("jealousy"))

    @property
    def outfit(self) -> str:
        return normalize_text(self.state.get("outfit", ""))

    @property
    def mode(self) -> str:
        return normalize_text(self.state.get("mode", ""))

    def _terapkan_efek(self, efek: dict[str, Any]) -> None:
        if not efek:
            return
        if all(self.state.get(key) == value for key, value in efek.items()):
            return
        self.state.update(efek)
        self._save()

    def adjust_affinity(self, delta: int) -> int:
        score = clamp_affinity(self.affinity + int(delta))
        self._terapkan_efek({"affinity": score})
        return score

    def apply_action(self, canonical_cmd: str) -> None:
        """Terapkan efek Gift/Punishment ke affinity, mood, energy, trust, jealousy."""
        self._terapkan_efek(
            apply_event(self.state, EmotionEvent("action", value=canonical_cmd))
        )

    def apply_turn(
        self, other_names: list[str] | None = None, *, decay: int | None = None
    ) -> None:
        """Terapkan efek giliran RP: energy berkurang, mention karakter lain memicu cemburu."""
        self._terapkan_efek(
            apply_event(
                self.state,
                EmotionEvent(
                    "turn",
                    other_names=tuple(other_names or ()),
                    decay=ENERGY_DECAY_PER_TURN if decay is None else decay,
                ),
            )
        )

    def set_outfit(self, value: str) -> str:
        outfit = normalize_text(value)
        if self.state.get("outfit") != outfit:
            self.state["outfit"] = outfit
            self._save()
        return outfit

    def set_mode(self, value: str) -> str:
        mode = normalize_text(value)
        if self.state.get("mode") != mode:
            self.state["mode"] = mode
            self._save()
        return mode

    def set_world_state(
        self,
        *,
        location: str | None = None,
        time_of_day: str | None = None,
        atmosphere: str | None = None,
    ) -> dict[str, str]:
        world = self.world_state
        if location is not None:
            world["location"] = str(location).strip()
        if time_of_day is not None:
            world["time_of_day"] = str(time_of_day).strip()
        if atmosphere is not None:
            world["atmosphere"] = str(atmosphere).strip()
        world = normalize_world_state(world)
        self.state["world_state"] = world
        self._save()
        return world

    def reset_affinity_world(self) -> None:
        defaults = default_gameplay_state()
        self._terapkan_efek(
            {
                "affinity": defaults["affinity"],
                "world_state": defaults["world_state"],
            }
        )

    def roleplay_context(self, user_name: str = "") -> str:
        return build_roleplay_context(
            self.state,
            user_name=user_name,
            char_name=self.card.get("name", ""),
        )

    def character_prompt(self, user_name: str = "") -> str:
        """Teks overlay prompt karakter aktif (kosong bila file tidak ada)."""
        overlay = load_character_prompt(
            self.char_id,
            char_name=self.card.get("name", ""),
            user_name=user_name,
        )
        return overlay.text

    def continuity_report(self, group: Any = None):
        return check_scene_continuity(
            self.state,
            char_id=self.char_id,
            char_name=self.card.get("name", ""),
            group=group,
        )

    def continuity_warning(self, group: Any = None) -> str:
        return self.continuity_report(group=group).warning_text()

    def _gabung_extra(self, user_name: str, extra_instruction: str = "") -> str:
        from core.runtime_settings import get_language, language_instruction

        context = self.roleplay_context(user_name)
        extra = (extra_instruction or "").strip()
        overlay = self.character_prompt(user_name)
        warning = self.continuity_warning()
        language = language_instruction() if get_language() != "id" else ""
        parts = [part for part in (language, extra, overlay, warning, context) if part]
        return "\n\n".join(parts)

    def build_extra_instruction(self, user_name: str, extra_instruction: str = "") -> str:
        """Gabungkan roleplay_context + instruksi tambahan untuk generate."""
        return self._gabung_extra(user_name, extra_instruction)

    async def recent_history_text(self, limit: int = 8) -> str:
        """Cuplikan histori chat utama (tanpa menulis/mengubah apa pun)."""
        chat = self.state.get("chat_id")
        if not chat:
            return ""
        try:
            rows = await self.bridge.ambil_pesan_terakhir(chat, limit=limit)
        except Exception as exc:
            logger.warning("[HISTORY %s] Gagal ambil riwayat: %s", self.char_id, exc)
            return ""
        lines: list[str] = []
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            speaker = row.get("speaker") or row.get("name") or row.get("role") or "Unknown"
            content = " ".join(str(row.get("content") or row.get("text") or "").split())
            if content:
                lines.append(f"{speaker}: {content[:300]}")
        return "\n".join(lines)

    async def temporary_reply(
        self,
        user_name: str,
        user_persona: str,
        prompt_text: str,
        *,
        extra_instruction: str = "",
        title_suffix: str = "temp",
    ) -> str:
        """Generate di chat sementara lalu hapus; chat RP utama tidak tersentuh."""
        await self.ensure_ready(user_name, user_persona)
        remote = self.state.get("remote_char_id")
        if not remote:
            raise RuntimeError("remote character tidak tersedia untuk chat sementara")
        temp_chat = await self.bridge.buat_chat(
            remote,
            f"{CHAT_TITLE_PREFIX}{self.card['name']} ({title_suffix})",
            user_name,
            settings=CHAT_SETTINGS,
            include_greetings=False,
        )
        try:
            await self.bridge.kirim_pesan(temp_chat, user_name, prompt_text)
            return await self.bridge.generate_balasan(
                temp_chat,
                self.card["name"],
                extra_instruction=extra_instruction,
            )
        finally:
            await self._hapus_chat_aman(temp_chat)

    async def summarize_memory(self) -> str:
        """Ringkas memori chat utama saat ini (best-effort, berbasis topik)."""
        chat = self.state.get("chat_id")
        if not chat:
            return ""
        try:
            raw = await self.bridge.ambil_dan_ringkas_memori(chat)
        except Exception as exc:
            logger.warning("[MEM %s] Gagal ringkas memori: %s", self.char_id, exc)
            return ""
        normalized = summarize_memory_text(raw or "")
        if normalized and normalized != (raw or "").strip():
            saver = getattr(self.bridge, "simpan_memori", None)
            if callable(saver):
                try:
                    await saver(chat, normalized)
                except Exception as exc:
                    logger.warning(
                        "[MEM %s] Gagal simpan memori ternormalisasi: %s",
                        self.char_id,
                        exc,
                    )
        return normalized or (raw or "").strip()

    async def apply_sleep(self, restore: int | None = None) -> None:
        """Pulihkan energi & majukan world_state ke pagi baru setelah tidur."""
        value = SLEEP_ENERGY_RESTORE if restore is None else restore
        self._terapkan_efek(
            apply_event(self.state, EmotionEvent("sleep", restore=value))
        )

    def _reset_remote_ids(self) -> None:
        self.state.pop("remote_char_id", None)
        self.state.pop("chat_id", None)
        self.state.pop("persona_sig", None)
        self.state.pop("card_hash", None)
        self.state["synced_lore_sigs"] = []
        self.state["settings_version"] = 0

    @staticmethod
    def _persona_sig(user_name: str, user_persona: str) -> str:
        return f"{user_name}::{user_persona}"

    def _character_payload(self, user_name: str, user_persona: str) -> dict[str, Any]:
        char_name = self.card["name"]
        instruction = susun_instruction(self.card, user_name, user_persona)
        global_prompt = load_global_system_prompt(char_name=char_name, user_name=user_name)
        overlay = load_character_prompt(
            self.char_id, char_name=char_name, user_name=user_name
        )
        if overlay and not overlay.override:
            instruction = f"{instruction}\n\n[PROMPT KARAKTER]\n{overlay.text}"
        effective_prompt = merge_character_prompt(global_prompt, overlay)
        rules_final = merge_rules(
            [f"Tetap dalam karakter sebagai {char_name}."], effective_prompt
        )

        reminder = f"Balaslah secara natural dalam roleplay sebagai {char_name}."
        if effective_prompt:
            reminder = f"{reminder}\n\n{effective_prompt}"

        greeting = (
            ganti_placeholder(self.card["first_mes"], char_name, user_name)
            if self.card.get("first_mes")
            else ""
        )
        return {
            "name": char_name,
            "description": ganti_placeholder(self.card.get("description", ""), char_name, user_name),
            "instruction": instruction,
            "reminder": reminder,
            "greeting": greeting,
            "strict_rules": rules_final,
        }

    @staticmethod
    def _lore_sig(item: dict[str, Any]) -> str:
        keys = "|".join(sorted(str(k) for k in item.get("keys", [])))
        return f"{keys}::{item.get('content', '')}"

    async def _sync_lore(self, remote_char_id: str, user_name: str) -> bool:
        desired = siapkan_semua_lore(self.card, user_name)
        # Bandingkan memakai content yang sudah di-replace placeholder agar cocok
        # dengan content yang tersimpan di bridge.
        desired_sigs = {self._lore_sig(item) for item in desired}

        # 404 dari karakter remote dibiarkan naik agar ensure_ready bisa reset total.
        remote = await self.bridge.ambil_lore(remote_char_id)

        remote_by_sig: dict[str, list[dict[str, Any]]] = {}
        for item in remote:
            remote_by_sig.setdefault(self._lore_sig(item), []).append(item)

        for sig, items in remote_by_sig.items():
            keep = 1 if sig in desired_sigs else 0
            for item in items[keep:]:
                lore_id = item.get("id")
                if not lore_id:
                    continue
                try:
                    await self.bridge.hapus_lore(lore_id)
                except httpx.HTTPError as exc:
                    logger.warning("[LORE %s] Gagal hapus lore lama: %s", self.char_id, exc)

        to_add = [item for item in desired if self._lore_sig(item) not in remote_by_sig]
        if to_add:
            try:
                await self.bridge.tambah_lore(remote_char_id, to_add)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404:
                    raise
                logger.warning("[LORE %s] Gagal tambah lore: %s", self.char_id, exc)
                return False
            except httpx.HTTPError as exc:
                logger.warning("[LORE %s] Gagal tambah lore: %s", self.char_id, exc)
                return False

        self.state["synced_lore_sigs"] = sorted(desired_sigs)
        return True

    async def _ensure_ready_locked(self, user_name: str, user_persona: str) -> str:
        sig = self._persona_sig(user_name, user_persona)
        remote = self.state.get("remote_char_id")

        if remote and self.state.get("persona_sig") != sig:
            logger.info("[PERSONA %s] Persona berubah, membuat ulang sesi bridge.", self.card["name"])
            await self._delete_remote(self.state.get("chat_id"), remote)
            self._reset_remote_ids()
            remote = None

        if not remote:
            payload = self._character_payload(user_name, user_persona)
            remote = await self.bridge.buat_karakter(payload)
            self.state["remote_char_id"] = remote
            self.state["persona_sig"] = sig
            self.state["settings_version"] = 0
            self.state["synced_lore_sigs"] = []
            self._save()

            if await self._sync_lore(remote, user_name):
                self.state["card_hash"] = hitung_card_hash(self.card)
            self._save()
        else:
            current_hash = hitung_card_hash(self.card)
            if self.state.get("card_hash") != current_hash:
                logger.info("[CARD %s] Kartu berubah, PATCH karakter & sinkron lore.", self.card["name"])
                payload = self._character_payload(user_name, user_persona)
                await self.bridge.patch_karakter(remote, payload)
                self.state["persona_sig"] = sig
                if await self._sync_lore(remote, user_name):
                    self.state["card_hash"] = current_hash
                self._save()

        chat = self.state.get("chat_id")
        if not chat:
            chat = await self.bridge.buat_chat(
                remote,
                f"{CHAT_TITLE_PREFIX}{self.card['name']}",
                user_name,
                settings=CHAT_SETTINGS,
            )
            self.state["chat_id"] = chat
            self.state["settings_version"] = CHAT_SETTINGS_VERSION
            self._save()
        elif self.state.get("settings_version") != CHAT_SETTINGS_VERSION:
            try:
                await self.bridge.simpan_pengaturan_chat(chat, CHAT_SETTINGS)
                self.state["settings_version"] = CHAT_SETTINGS_VERSION
                self._save()
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404:
                    raise
                logger.warning("[CHAT %s] Gagal upgrade settings chat: %s", self.char_id, exc)
            except httpx.HTTPError as exc:
                logger.warning("[CHAT %s] Gagal upgrade settings chat: %s", self.char_id, exc)

        return chat

    async def ensure_ready(self, user_name: str, user_persona: str) -> str:
        async with self._lock:
            for attempt in range(2):
                try:
                    return await self._ensure_ready_locked(user_name, user_persona)
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code == 404 and attempt == 0:
                        logger.warning(
                            "[SESSION %s] Remote 404, bersihkan remote lalu coba lagi.",
                            self.char_id,
                        )
                        await self._delete_remote(
                            self.state.get("chat_id"), self.state.get("remote_char_id")
                        )
                        self._reset_remote_ids()
                        self._save()
                        continue
                    raise
            raise RuntimeError("ensure_ready gagal setelah reset")

    async def recover_after_404(self, user_name: str, user_persona: str) -> str:
        async with self._lock:
            await self._delete_remote(self.state.get("chat_id"), self.state.get("remote_char_id"))
            self._reset_remote_ids()
            self._save()
        return await self.ensure_ready(user_name, user_persona)

    async def _delete_remote(self, chat_id: Optional[str], remote_char_id: Optional[str]) -> None:
        if chat_id:
            try:
                await self.bridge.hapus_chat(chat_id)
            except httpx.HTTPError as exc:
                logger.warning("[CLEANUP %s] Gagal hapus chat remote: %s", self.char_id, exc)
        if remote_char_id:
            try:
                await self.bridge.hapus_karakter(remote_char_id)
            except httpx.HTTPError as exc:
                logger.warning("[CLEANUP %s] Gagal hapus karakter remote: %s", self.char_id, exc)

    async def reset_chat(self, user_name: str, keep_memory: bool) -> tuple[str, bool]:
        """Ganti chat remote. ``keep_memory`` memindahkan ringkasan memori ke chat baru."""
        async with self._lock:
            summary = ""
            memory_saved = False
            old_chat = self.state.get("chat_id")
            remote = self.state.get("remote_char_id")

            if old_chat and keep_memory:
                try:
                    summary = await self.bridge.ambil_dan_ringkas_memori(old_chat)
                except httpx.HTTPError as exc:
                    logger.warning("[MEM %s] Gagal ringkas memori: %s", self.char_id, exc)

            if old_chat:
                try:
                    await self.bridge.hapus_chat(old_chat)
                except httpx.HTTPError as exc:
                    logger.warning("[CLEANUP %s] Gagal hapus chat lama: %s", self.char_id, exc)

            if remote:
                try:
                    new_chat = await self.bridge.buat_chat(
                        remote,
                        f"{CHAT_TITLE_PREFIX}{self.card['name']}",
                        user_name,
                        settings=CHAT_SETTINGS,
                    )
                    self.state["chat_id"] = new_chat
                    self.state["settings_version"] = CHAT_SETTINGS_VERSION
                    if keep_memory and summary:
                        try:
                            await self.bridge.simpan_memori(new_chat, summary)
                            memory_saved = True
                        except httpx.HTTPError as exc:
                            logger.warning("[MEM %s] Gagal simpan memori ke chat baru: %s", self.char_id, exc)
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code == 404:
                        self._reset_remote_ids()
                    else:
                        raise
            else:
                self.state.pop("chat_id", None)

            self._save()
            return summary, memory_saved

    async def clear(self) -> None:
        async with self._lock:
            await self._delete_remote(self.state.get("chat_id"), self.state.get("remote_char_id"))
            self._reset_remote_ids()
            self.state.update(default_gameplay_state())
            self._save()

    async def memory(self) -> str:
        chat = self.state.get("chat_id")
        if not chat:
            return ""
        return await self.bridge.ambil_memori(chat)

    async def memory_context(self) -> str:
        """Memori jangka panjang terformat untuk disuntik ke extra_instruction."""
        try:
            raw = await self.memory()
        except Exception as exc:
            logger.warning("[MEM %s] Gagal ambil memori: %s", self.char_id, exc)
            return ""
        return format_memory_context(raw or "")

    async def last_messages(self, limit: int = 6) -> list[dict[str, Any]]:
        chat = self.state.get("chat_id")
        if not chat:
            return []
        return await self.bridge.ambil_pesan_terakhir(chat, limit=limit)

    @staticmethod
    def _index_balasan_terakhir(messages: list[dict[str, Any]]) -> Optional[int]:
        for index in range(len(messages) - 1, -1, -1):
            if messages[index].get("role") == "assistant":
                return index
        return None

    async def _buat_chat_klon(
        self,
        meta: dict[str, Any],
        messages: list[dict[str, Any]],
    ) -> str:
        char_ids = meta.get("character_ids") or []
        remote = self.remote_char_id or (char_ids[0] if char_ids else None)
        if not remote:
            raise RuntimeError("remote character tidak tersedia untuk kloning chat")

        new_chat = await self.bridge.buat_chat(
            remote,
            str(meta.get("title") or f"{CHAT_TITLE_PREFIX}{self.card['name']}"),
            str(meta.get("user_name") or "User"),
            settings=meta.get("settings") or CHAT_SETTINGS,
            include_greetings=False,
        )
        try:
            memory = str(meta.get("memory") or "").strip()
            if memory:
                await self.bridge.simpan_memori(new_chat, memory)
            for message in messages:
                content = str(message.get("content") or "").strip()
                if not content:
                    continue
                await self.bridge.kirim_pesan_mentah(
                    new_chat,
                    str(message.get("role") or "user"),
                    content,
                    speaker=message.get("speaker") or None,
                )
            return new_chat
        except BaseException:
            await self._hapus_chat_aman(new_chat)
            raise

    async def _hapus_chat_aman(self, chat_id: Optional[str]) -> None:
        if not chat_id:
            return
        try:
            await self.bridge.hapus_chat(chat_id)
        except httpx.HTTPError as exc:
            logger.warning("[CLEANUP %s] Gagal hapus chat %s: %s", self.char_id, chat_id, exc)

    async def _ganti_chat_lama(self, old_chat: Optional[str], new_chat: str) -> None:
        self.state["chat_id"] = new_chat
        self.state["settings_version"] = CHAT_SETTINGS_VERSION
        self._save()
        if old_chat and old_chat != new_chat:
            await self._hapus_chat_aman(old_chat)

    async def regenerate_last(
        self,
        user_name: str,
        user_persona: str,
        extra_instruction: str = "",
    ) -> Optional[str]:
        """Buat ulang balasan assistant terakhir dengan histori sebelumnya."""
        await self.ensure_ready(user_name, user_persona)
        async with self._lock:
            chat = self.state.get("chat_id")
            if not chat:
                return None
            meta = await self.bridge.ambil_chat(chat)
            if not meta:
                return None
            messages = await self.bridge.daftar_pesan(chat, limit=200)
            last_index = self._index_balasan_terakhir(messages)
            if last_index is None:
                return None

            remaining = messages[:last_index] + messages[last_index + 1 :]
            new_chat = await self._buat_chat_klon(meta, remaining)
            try:
                balasan = await self.bridge.generate_balasan(
                    new_chat,
                    self.card["name"],
                    extra_instruction=self._gabung_extra(user_name, extra_instruction),
                )
            except BaseException:
                await self._hapus_chat_aman(new_chat)
                raise
            await self._ganti_chat_lama(chat, new_chat)
            return (balasan or "").strip()

    async def continue_last(
        self,
        user_name: str,
        user_persona: str,
        instruction: str = "",
    ) -> Optional[tuple[str, str]]:
        """Lanjutkan balasan terakhir; kembalikan (teks_lama, teks_gabungan)."""
        await self.ensure_ready(user_name, user_persona)
        async with self._lock:
            chat = self.state.get("chat_id")
            if not chat:
                return None
            messages = await self.bridge.daftar_pesan(chat, limit=200)
            last_index = self._index_balasan_terakhir(messages)
            if last_index is None:
                return None
            old_content = str(messages[last_index].get("content") or "").strip()
            old_id = messages[last_index].get("id")

            extra = (
                "Lanjutkan pesan terakhirmu yang mungkin terpotong. Tulis HANYA lanjutan "
                "teksnya mulai tepat setelah kalimat terakhir, tanpa mengulang bagian yang "
                "sudah ada dan tanpa membuka pesan baru."
            )
            if instruction.strip():
                extra += f" Arahan tambahan: {instruction.strip()}"
            extra = self._gabung_extra(user_name, extra)

            continuation = (
                await self.bridge.generate_balasan(
                    chat, self.card["name"], extra_instruction=extra
                )
            ).strip()
            if not continuation:
                return old_content, old_content

            merged = f"{old_content}\n{continuation}".strip() if old_content else continuation

            # Rapikan histori remote: gabungkan dua pesan assistant menjadi satu.
            try:
                meta = await self.bridge.ambil_chat(chat)
                after_messages = await self.bridge.daftar_pesan(chat, limit=200)
                new_last = self._index_balasan_terakhir(after_messages)
                if meta and new_last is not None and new_last != last_index:
                    target_index = None
                    if old_id:
                        for j, message in enumerate(after_messages):
                            if message.get("id") == old_id:
                                target_index = j
                                break
                    if target_index is None and last_index < len(after_messages):
                        if after_messages[last_index].get("role") == "assistant":
                            target_index = last_index
                    if target_index is not None:
                        cleaned: list[dict[str, Any]] = []
                        for j, message in enumerate(after_messages):
                            if j == new_last:
                                continue
                            if j == target_index:
                                message = {**message, "content": merged}
                            cleaned.append(message)
                        new_chat = await self._buat_chat_klon(meta, cleaned)
                        await self._ganti_chat_lama(chat, new_chat)
            except Exception as exc:
                logger.warning(
                    "[CONTINUE %s] Gagal merapikan histori remote: %s", self.char_id, exc
                )

            return old_content, merged

    async def edit_last(
        self,
        user_name: str,
        user_persona: str,
        new_text: str,
    ) -> bool:
        """Ganti teks balasan assistant terakhir di histori remote."""
        new_text = (new_text or "").strip()
        if not new_text:
            return False
        await self.ensure_ready(user_name, user_persona)
        async with self._lock:
            chat = self.state.get("chat_id")
            if not chat:
                return False
            meta = await self.bridge.ambil_chat(chat)
            if not meta:
                return False
            messages = await self.bridge.daftar_pesan(chat, limit=200)
            last_index = self._index_balasan_terakhir(messages)
            if last_index is None:
                return False
            edited = []
            for index, message in enumerate(messages):
                if index == last_index:
                    message = {**message, "content": new_text}
                edited.append(message)
            new_chat = await self._buat_chat_klon(meta, edited)
            await self._ganti_chat_lama(chat, new_chat)
            return True
