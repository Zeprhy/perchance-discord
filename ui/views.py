from __future__ import annotations

import logging
from typing import Any

import discord

from commands.images import kirim_imagine
from core.config import DEFAULT_USER_NAME, DEFAULT_USER_PERSONA
from core.errors import bridge_error_message
from core.prompts import load_user_persona
from ui.formatter import (
    build_formatted_payloads,
    edit_formatted_message,
    embed_color_for_session,
)

logger = logging.getLogger(__name__)


class RPResponseView(discord.ui.View):
    """Tombol interaktif di bawah balasan RP terbaru karakter."""

    def __init__(self, bot: Any, *, timeout: float = 600.0) -> None:
        super().__init__(timeout=timeout)
        self.bot = bot
        self.message: Any = None
        self._busy = False

    def attach_message(self, message: Any) -> None:
        self.message = message

    def disable_all(self) -> None:
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        self.stop()

    async def on_timeout(self) -> None:
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except Exception:
                pass

    def _allowed(self, interaction: Any) -> bool:
        user = getattr(interaction, "user", None)
        if getattr(user, "bot", False):
            return False
        if self.message is not None:
            channel = getattr(interaction, "channel", None)
            msg_channel = getattr(self.message, "channel", None)
            if (
                channel is not None
                and msg_channel is not None
                and getattr(channel, "id", None) != getattr(msg_channel, "id", None)
            ):
                return False
        return True

    async def _begin(self, interaction: Any) -> bool:
        if not self._allowed(interaction):
            try:
                await interaction.response.send_message(
                    "*(Tombol ini tidak dapat digunakan di sini.)*", ephemeral=True
                )
            except Exception:
                pass
            return False
        if self._busy:
            try:
                await interaction.response.send_message(
                    "*(Masih diproses, mohon tunggu...)*", ephemeral=True
                )
            except Exception:
                pass
            return False
        self._busy = True
        try:
            await interaction.response.defer(thinking=True)
        except TypeError:
            try:
                await interaction.response.defer()
            except Exception:
                pass
        except Exception:
            pass
        return True

    async def _finish(self, interaction: Any, text: str) -> None:
        try:
            await interaction.edit_original_response(content=text)
        except Exception:
            try:
                await interaction.followup.send(text, ephemeral=True)
            except Exception:
                pass

    async def _notify(self, interaction: Any, text: str) -> None:
        await self._finish(interaction, text)

    def _target_message(self, interaction: Any) -> Any:
        return self.message or getattr(interaction, "message", None)

    async def _update_reply(self, interaction: Any, text: str) -> None:
        target = self._target_message(interaction)
        embed_color = embed_color_for_session(getattr(self.bot, "session", None))
        if target is not None:
            try:
                if await edit_formatted_message(target, text, embed_color=embed_color):
                    return
            except Exception as exc:
                logger.warning("[BUTTON] Gagal edit pesan balasan: %s", exc)
        channel = getattr(target, "channel", None) or getattr(interaction, "channel", None)
        if channel is None:
            return
        for payload in build_formatted_payloads(text, embed_color=embed_color):
            if "embed" in payload:
                await channel.send(embed=payload["embed"])
            else:
                await channel.send(payload["content"])

    @staticmethod
    def _user_identity() -> tuple[str, str]:
        return load_user_persona(DEFAULT_USER_NAME, DEFAULT_USER_PERSONA)

    @discord.ui.button(
        label="Regenerate",
        emoji="🔄",
        style=discord.ButtonStyle.secondary,
        custom_id="rp_regenerate",
    )
    async def regenerate_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._begin(interaction):
            return
        try:
            user_name, user_persona = self._user_identity()
            async with self.bot.turn_lock:
                balasan = await self.bot.session.regenerate_last(user_name, user_persona)
            if not balasan or not balasan.strip():
                await self._notify(
                    interaction, "*Belum ada balasan karakter yang bisa di-regenerate.*"
                )
                return
            await self._update_reply(interaction, balasan)
            await self._finish(interaction, "🔄 Balasan diperbarui.")
        except Exception as exc:
            logger.warning("[BUTTON] Regenerate gagal: %s", exc)
            await self._notify(interaction, bridge_error_message(exc))
        finally:
            self._busy = False

    @discord.ui.button(
        label="Lanjut",
        emoji="▶️",
        style=discord.ButtonStyle.primary,
        custom_id="rp_continue",
    )
    async def continue_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._begin(interaction):
            return
        try:
            user_name, user_persona = self._user_identity()
            async with self.bot.turn_lock:
                hasil = await self.bot.session.continue_last(user_name, user_persona)
            if hasil is None:
                await self._notify(
                    interaction, "*Belum ada balasan karakter yang bisa dilanjutkan.*"
                )
                return
            old_text, merged = hasil
            if (merged or "").strip() == (old_text or "").strip():
                await self._notify(interaction, "*Tidak ada lanjutan yang dihasilkan.*")
                return
            await self._update_reply(interaction, merged)
            await self._finish(interaction, "▶️ Balasan dilanjutkan.")
        except Exception as exc:
            logger.warning("[BUTTON] Lanjut gagal: %s", exc)
            await self._notify(interaction, bridge_error_message(exc))
        finally:
            self._busy = False

    @discord.ui.button(
        label="Imagine",
        emoji="🖼️",
        style=discord.ButtonStyle.success,
        custom_id="rp_imagine",
    )
    async def imagine_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._begin(interaction):
            return
        try:
            target = self._target_message(interaction)
            if target is None:
                await self._notify(interaction, "*Pesan balasan tidak ditemukan.*")
                return
            await kirim_imagine(self.bot, target)
            await self._finish(interaction, "🖼️ Ilustrasi dikirim.")
        except Exception as exc:
            logger.warning("[BUTTON] Imagine gagal: %s", exc)
            await self._notify(interaction, bridge_error_message(exc))
        finally:
            self._busy = False
