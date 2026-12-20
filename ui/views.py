from __future__ import annotations

import logging
from typing import Any, Optional, Sequence

import discord

from commands.images import kirim_imagine
from core.config import DEFAULT_USER_NAME, DEFAULT_USER_PERSONA
from core.errors import bridge_error_message
from core.prompts import load_user_persona
from core.vn_choices import MAX_VN_CHOICES
from ui.formatter import (
    build_formatted_payloads,
    edit_formatted_message,
    embed_color_for_session,
)

logger = logging.getLogger(__name__)

MAX_VN_BUTTON_ROWS = 4
MAX_VN_BUTTONS_PER_ROW = 5


class RPResponseView(discord.ui.View):
    """Tombol interaktif di bawah balasan RP terbaru karakter."""

    def __init__(
        self,
        bot: Any,
        *,
        timeout: float = 600.0,
        choices: Sequence[Any] = (),
        invoker_id: Optional[int] = None,
    ) -> None:
        super().__init__(timeout=timeout)
        self.bot = bot
        self.message: Any = None
        self._busy = False
        self.choices = list(choices)
        self.invoker_id = invoker_id
        self._add_choice_buttons(self.choices)

    def _add_choice_buttons(self, choices: Sequence[Any]) -> None:
        limit = min(len(choices), MAX_VN_CHOICES)
        for index in range(limit):
            choice = choices[index]
            row = 1 + index // MAX_VN_BUTTONS_PER_ROW
            if row > MAX_VN_BUTTON_ROWS:
                break
            button = discord.ui.Button(
                label=getattr(choice, "label", None) or getattr(choice, "text", str(choice)),
                style=discord.ButtonStyle.secondary,
                custom_id=f"vn_choice_{index}",
                row=row,
            )
            button.callback = self._make_choice_callback(choice)
            self.add_item(button)

    def _make_choice_callback(self, choice: Any):
        async def callback(interaction: discord.Interaction) -> None:
            await self._on_choice(interaction, choice)

        return callback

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
        if self.invoker_id is not None:
            user_id = getattr(user, "id", None)
            if user_id is not None and int(user_id) != int(self.invoker_id):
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

    async def _on_choice(self, interaction: Any, choice: Any) -> None:
        if not await self._begin(interaction):
            return
        target = self._target_message(interaction)
        try:
            if target is None:
                await self._notify(interaction, "*Pesan balasan tidak ditemukan.*")
                return
            choice_text = (getattr(choice, "text", None) or str(choice)).strip()
            if not choice_text:
                await self._notify(interaction, "*Pilihan tidak valid.*")
                return

            # Nonaktifkan tombol lama dulu agar tidak ada klik ganda.
            self.disable_all()
            try:
                await target.edit(view=self)
            except Exception:
                pass

            user_name, user_persona = self._user_identity()
            other_names = []
            finder = getattr(self.bot, "_other_character_names", None)
            if callable(finder):
                try:
                    other_names = finder(choice_text, target) or []
                except Exception:
                    other_names = []
            turn_fn = getattr(self.bot, "_catat_turn_rpg", None)
            if callable(turn_fn):
                try:
                    await turn_fn(other_names)
                except Exception:
                    pass
            await self.bot.kirim_dan_balas(
                target,
                choice_text,
                user_name,
                user_persona,
                format_rp=True,
                invoker_id=getattr(getattr(interaction, "user", None), "id", None),
            )
            await self._finish(interaction, "✅ Pilihan dikirim.")
        except Exception as exc:
            logger.warning("[BUTTON] Pilihan VN gagal: %s", exc)
            await self._notify(interaction, bridge_error_message(exc))
        finally:
            self._busy = False

    @discord.ui.button(
        label="Regenerate",
        emoji="🔄",
        style=discord.ButtonStyle.secondary,
        custom_id="rp_regenerate",
        row=0,
    )
    async def regenerate_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._begin(interaction):
            return
        bridge = getattr(self.bot, "bridge", None)
        session = getattr(self.bot, "session", None)
        chat_id = getattr(session, "chat_id", None)
        cancel = getattr(bridge, "cancel_active", None)
        if chat_id and callable(cancel):
            try:
                cancel(chat_id)
            except Exception:
                pass
        button.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except Exception:
                pass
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
        row=0,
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
        row=0,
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
