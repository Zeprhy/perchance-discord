"""GUI Discord untuk pengaturan Nudge per-channel (kontrol interaksi otomatis)."""
from __future__ import annotations

import logging
from typing import Any, Optional

import discord

from core.nudge_settings import NudgeSettings, NudgeSettingsStore

logger = logging.getLogger(__name__)

TALKATIVENESS_LABELS: dict[str, str] = {
    "silent": "🤐 Silent",
    "shy": "😐 Shy",
    "balanced": "⚖️ Balanced",
    "talkative": "🗣️ Talkative",
    "very_talkative": "💬 Very Talkative",
    "custom": "🔢 Custom",
}

SCENE_EVENT_LABELS: dict[str, str] = {
    "rare": "🌙 Rare",
    "occasional": "☁️ Occasional",
    "frequent": "🌦️ Frequent",
    "very_frequent": "⚡ Very Frequent",
}


class NudgeAdvancedModal(discord.ui.Modal, title="Pengaturan Lanjutan Nudge"):
    """Modal input angka untuk advanced settings (idle, cooldown, max/hour, min interval)."""

    def __init__(self, view: "NudgeView") -> None:
        super().__init__()
        self.view = view

        self.idle_seconds = discord.ui.TextInput(
            label="Minimum idle duration (detik)",
            placeholder="180",
            required=True,
            min_length=1,
            max_length=6,
        )
        self.cooldown = discord.ui.TextInput(
            label="Cooldown antar inisiatif (detik)",
            placeholder="300",
            required=True,
            min_length=1,
            max_length=6,
        )
        self.max_per_hour = discord.ui.TextInput(
            label="Maks interaksi per jam",
            placeholder="3",
            required=True,
            min_length=1,
            max_length=3,
        )
        self.min_scene_event_interval = discord.ui.TextInput(
            label="Jeda min antar scene event (detik)",
            placeholder="60",
            required=True,
            min_length=1,
            max_length=6,
        )
        self.talkativeness_custom = discord.ui.TextInput(
            label="Talkativeness custom (0-100, kosongkan untuk preset)",
            placeholder="70",
            required=False,
            min_length=1,
            max_length=3,
        )

        self.add_item(self.idle_seconds)
        self.add_item(self.cooldown)
        self.add_item(self.max_per_hour)
        self.add_item(self.min_scene_event_interval)
        self.add_item(self.talkativeness_custom)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            idle = float(self.idle_seconds.value or "180")
            cool = float(self.cooldown.value or "300")
            maxhp = int(self.max_per_hour.value or "3")
            min_sei = float(self.min_scene_event_interval.value or "60")
        except ValueError:
            await interaction.response.send_message(
                "❌ Nilai harus berupa angka.", ephemeral=True
            )
            return

        if idle < 10:
            await interaction.response.send_message(
                "❌ Idle duration minimal 10 detik.", ephemeral=True
            )
            return
        if maxhp < 1 or maxhp > 24:
            await interaction.response.send_message(
                "❌ Maks interaksi per jam harus 1-24.", ephemeral=True
            )
            return
        if min_sei < 0:
            await interaction.response.send_message(
                "❌ Jeda scene event tidak boleh negatif.", ephemeral=True
            )
            return

        # Talkativeness custom (opsional, 0-100)
        custom_raw = (self.talkativeness_custom.value or "").strip()
        if custom_raw:
            try:
                custom_val = int(custom_raw)
            except ValueError:
                await interaction.response.send_message(
                    "❌ Talkativeness custom harus berupa angka 0-100.", ephemeral=True
                )
                return
            if custom_val < 0 or custom_val > 100:
                await interaction.response.send_message(
                    "❌ Talkativeness custom harus antara 0 dan 100.", ephemeral=True
                )
                return
        else:
            custom_val = None

        settings = self.view._collect_settings_from_ui()
        settings.idle_seconds = idle
        settings.cooldown = cool
        settings.max_per_hour = maxhp
        settings.min_scene_event_interval = min_sei
        if custom_val is not None:
            settings.talkativeness = "custom"
            settings.talkativeness_value = custom_val
        self.view._save_settings(int(self.view.channel_id), settings)
        await interaction.response.edit_message(embed=self.view.build_embed(), view=self.view)
        await interaction.followup.send(
            "✅ Pengaturan lanjutan Nudge diperbarui.", ephemeral=True
        )


class NudgeView(discord.ui.View):
    """Tombol + select menu untuk mengatur Nudge per-channel."""

    def __init__(
        self,
        store: NudgeSettingsStore,
        channel_id: Any,
        *,
        invoker_id: Optional[int] = None,
        timeout: float = 300.0,
        coordinator: Any = None,
        global_proactive_enabled: Optional[bool] = None,
    ) -> None:
        super().__init__(timeout=timeout)
        self.store = store
        self.channel_id = channel_id
        self.invoker_id = invoker_id
        self.coordinator = coordinator
        self.global_proactive_enabled = global_proactive_enabled
        self._busy = False

        settings = self.store.get(channel_id)
        self._add_select_menu(settings)
        self._add_buttons(settings)

    def _add_select_menu(self, settings: NudgeSettings) -> None:
        select = discord.ui.Select(
            placeholder="Pilih kategori pengaturan",
            custom_id="nudge_category_select",
            min_values=1,
            max_values=1,
        )
        select.add_option(
            label="Main Toggle",
            value="main_toggle",
            description="Aktifkan/nonaktifkan Nudge untuk channel ini",
        )
        select.add_option(
            label="Talkativeness",
            value="talkativeness",
            description=f"Saat ini: {TALKATIVENESS_LABELS[settings.talkativeness]}",
        )
        select.add_option(
            label="Scene Event Frequency",
            value="scene_event_frequency",
            description=f"Saat ini: {SCENE_EVENT_LABELS[settings.scene_event_frequency]}",
        )
        select.add_option(
            label="Interaction Behavior",
            value="interaction_behavior",
            description="Toggle karakter-ke-karakter, user, solo, event",
        )
        select.add_option(
            label="Advanced Settings",
            value="advanced",
            description="Idle, cooldown, maks/jam, jeda scene event",
        )
        select.add_option(
            label="Reset to Default",
            value="reset",
            description="Hapus override, kembali ke .env default",
        )
        select.callback = self._on_select
        self.add_item(select)

    def _add_buttons(self, settings: NudgeSettings) -> None:
        enabled_label = "🔕 Matikan Nudge" if settings.enabled else "🔔 Nyalakan Nudge"
        self.btn_toggle = discord.ui.Button(
            label=enabled_label,
            style=discord.ButtonStyle.danger if settings.enabled else discord.ButtonStyle.success,
            custom_id="nudge_toggle",
            row=1,
        )
        self.btn_toggle.callback = self._on_toggle

        self.btn_save = discord.ui.Button(
            label="💾 Simpan",
            style=discord.ButtonStyle.primary,
            custom_id="nudge_save",
            row=1,
        )
        self.btn_save.callback = self._on_save

        self.btn_cancel = discord.ui.Button(
            label="❌ Batal",
            style=discord.ButtonStyle.secondary,
            custom_id="nudge_cancel",
            row=1,
        )
        self.btn_cancel.callback = self._on_cancel

        self.btn_advanced = discord.ui.Button(
            label="⚙️ Advanced",
            style=discord.ButtonStyle.secondary,
            custom_id="nudge_advanced",
            row=1,
        )
        self.btn_advanced.callback = self._on_advanced

        for btn in (self.btn_toggle, self.btn_save, self.btn_cancel, self.btn_advanced):
            self.add_item(btn)

    def build_embed(self) -> discord.Embed:
        settings = self.store.get(self.channel_id)
        status_en = "Enabled" if settings.enabled else "Disabled"
        status_id = "✅ Aktif" if settings.enabled else "❌ Nonaktif"
        embed = discord.Embed(
            title=f"⚙️ Nudge — {status_en}",
            description=f"Status: {status_id}\nGunakan select menu di bawah untuk mengubah pengaturan.",
            color=discord.Color.blue(),
        )
        embed.add_field(
            name="Talkativeness",
            value=TALKATIVENESS_LABELS[settings.talkativeness],
            inline=True,
        )
        embed.add_field(
            name="Scene Event Frequency",
            value=SCENE_EVENT_LABELS[settings.scene_event_frequency],
            inline=True,
        )
        embed.add_field(
            name="Interaksi K-K",
            value="✅" if settings.allow_character_to_character else "❌",
            inline=True,
        )
        embed.add_field(
            name="Interaksi K-User",
            value="✅" if settings.allow_character_to_user else "❌",
            inline=True,
        )
        embed.add_field(
            name="Aktivitas Solo",
            value="✅" if settings.allow_solo_activity else "❌",
            inline=True,
        )
        embed.add_field(
            name="Event Acak",
            value="✅" if settings.allow_random_scene_events else "❌",
            inline=True,
        )
        embed.add_field(
            name="Advanced",
            value=f"Idle: {settings.idle_seconds:.0f}s, Cooldown: {settings.cooldown:.0f}s, "
            f"Maks/jam: {settings.max_per_hour}",
            inline=False,
        )
        return embed

    def _has_permission(
        self,
        interaction: Any,
        guild_perms_administrator: bool,
        channel_perms_manage_channels: bool,
    ) -> bool:
        """DM diizinkan; guild butuh administrator atau manage_channels."""
        user = getattr(interaction, "user", None)
        if user is not None and getattr(user, "bot", False):
            return False
        if self.invoker_id is not None:
            user_id = getattr(user, "id", None)
            if user_id is not None and int(user_id) != int(self.invoker_id):
                return False
        guild = getattr(interaction, "guild", None)
        if guild is None:
            return True  # DM: izinkan
        return bool(guild_perms_administrator or channel_perms_manage_channels)

    def _check_permission(self, interaction: Any) -> bool:
        """Ekstrak permission dari interaction dan jalankan _has_permission."""
        guild = getattr(interaction, "guild", None)
        guild_perms_admin = False
        channel_perms_manage = False
        if guild is not None:
            guild_perms = getattr(interaction, "guild_permissions", None)
            guild_perms_admin = bool(
                getattr(guild_perms, "administrator", False)
            )
            channel = getattr(interaction, "channel", None)
            if channel is not None:
                try:
                    channel_perms = channel.permissions_for(getattr(interaction, "user", None))
                    channel_perms_manage = bool(
                        getattr(channel_perms, "manage_channels", False)
                    )
                except Exception:
                    channel_perms_manage = False
        return self._has_permission(
            interaction, guild_perms_admin, channel_perms_manage
        )

    def _collect_settings_from_ui(self) -> NudgeSettings:
        """Ambil settings saat ini dari store (UI callback akan memodifikasi)."""
        return self.store.get(self.channel_id)

    def _save_settings(self, channel_id: Any, settings: NudgeSettings) -> None:
        """Simpan ke store lalu terapkan langsung ke coordinator (tanpa restart)."""
        self.store.set(channel_id, settings)
        self._apply_runtime(settings)

    def _apply_runtime(self, settings: Optional[NudgeSettings] = None) -> None:
        """Terapkan settings ke coordinator runtime; aman untuk fake/legacy object."""
        coordinator = self.coordinator
        if coordinator is None:
            return
        apply = getattr(coordinator, "apply_nudge_settings", None)
        if not callable(apply):
            return
        try:
            apply(
                self.channel_id,
                settings,
                global_proactive_enabled=self.global_proactive_enabled,
            )
        except TypeError:
            # Kompatibilitas dengan coordinator versi lama yang hanya menerima
            # channel_id atau (channel_id, global_proactive_enabled).
            try:
                apply(self.channel_id)
            except Exception as exc:  # pragma: no cover - defensif
                logger.warning("[NUDGE] Gagal menerapkan settings: %s", exc)
                return
        except Exception as exc:  # pragma: no cover - defensif
            logger.warning("[NUDGE] Gagal menerapkan settings: %s", exc)
            return

        # Pastikan loop proaktif hidup lagi bila Nudge dinyalakan setelah sempat
        # tidak berjalan (mis. channel semula off). Idempoten.
        start = getattr(coordinator, "start_proactive", None)
        if (
            callable(start)
            and getattr(coordinator, "proactive_enabled", False)
            and self.global_proactive_enabled is not False
        ):
            try:
                start()
            except RuntimeError:
                # Tidak ada event loop berjalan (mis. dipanggil dari tes sinkron).
                pass
            except Exception as exc:  # pragma: no cover - defensif
                logger.warning("[NUDGE] Gagal memulai proactive loop: %s", exc)

    # ── Select menu callback ──

    async def _on_select(self, interaction: discord.Interaction) -> None:
        if not await self._begin(interaction):
            return
        if not self._check_permission(interaction):
            await interaction.response.send_message(
                "❌ Anda tidak memiliki izin untuk mengubah pengaturan Nudge "
                "(diperlukan administrator atau manage_channels).",
                ephemeral=True,
            )
            self._busy = False
            return
        select = interaction.data.get("values", [None])[0] if interaction.data else None
        settings = self.store.get(self.channel_id)

        if select == "main_toggle":
            settings.enabled = not settings.enabled
            self._save_settings(self.channel_id, settings)
            await interaction.response.edit_message(
                embed=self.build_embed(), view=self
            )
            await interaction.followup.send(
                f"✅ Nudge {'diaktifkan' if settings.enabled else 'dinonaktifkan'} untuk channel ini.",
                ephemeral=True,
            )
        elif select == "talkativeness":
            await self._cycle_talkativeness(interaction, settings)
        elif select == "scene_event_frequency":
            await self._cycle_scene_event_frequency(interaction, settings)
        elif select == "interaction_behavior":
            await self._toggle_interaction(interaction, settings)
        elif select == "advanced":
            await interaction.response.send_modal(NudgeAdvancedModal(self))
        elif select == "reset":
            self.store.reset(self.channel_id)
            self._apply_runtime(self.store.get(self.channel_id))
            await interaction.response.edit_message(
                embed=self.build_embed(), view=self
            )
            await interaction.followup.send(
                "✅ Override dihapus, kembali ke .env default.", ephemeral=True
            )
        self._busy = False

    async def _cycle_talkativeness(
        self, interaction: discord.Interaction, settings: NudgeSettings
    ) -> None:
        order = [
            "silent",
            "shy",
            "balanced",
            "talkative",
            "very_talkative",
        ]
        idx = order.index(settings.talkativeness) if settings.talkativeness in order else 1
        settings.talkativeness = order[(idx + 1) % len(order)]
        settings.talkativeness_value = None
        self._save_settings(self.channel_id, settings)
        await interaction.response.edit_message(embed=self.build_embed(), view=self)
        await interaction.followup.send(
            f"✅ Talkativeness diatur ke {TALKATIVENESS_LABELS[settings.talkativeness]}.",
            ephemeral=True,
        )

    async def _cycle_scene_event_frequency(
        self, interaction: discord.Interaction, settings: NudgeSettings
    ) -> None:
        order = ["rare", "occasional", "frequent", "very_frequent"]
        idx = (
            order.index(settings.scene_event_frequency)
            if settings.scene_event_frequency in order
            else 1
        )
        settings.scene_event_frequency = order[(idx + 1) % len(order)]
        self._save_settings(self.channel_id, settings)
        await interaction.response.edit_message(embed=self.build_embed(), view=self)
        await interaction.followup.send(
            f"✅ Scene event frequency diatur ke {SCENE_EVENT_LABELS[settings.scene_event_frequency]}.",
            ephemeral=True,
        )

    async def _toggle_interaction(
        self, interaction: discord.Interaction, settings: NudgeSettings
    ) -> None:
        # Toggle all four interaction booleans together for simplicity in select menu
        any_off = not (
            settings.allow_character_to_character
            and settings.allow_character_to_user
            and settings.allow_solo_activity
            and settings.allow_random_scene_events
        )
        settings.allow_character_to_character = any_off
        settings.allow_character_to_user = any_off
        settings.allow_solo_activity = any_off
        settings.allow_random_scene_events = any_off
        self._save_settings(self.channel_id, settings)
        await interaction.response.edit_message(embed=self.build_embed(), view=self)
        await interaction.followup.send(
            f"✅ Interaksi {'diaktifkan' if any_off else 'dinonaktifkan'} (semua kategori).",
            ephemeral=True,
        )

    # ── Button callbacks ──

    async def _begin(self, interaction: discord.Interaction) -> bool:
        if self._busy:
            try:
                await interaction.response.send_message(
                    "⏳ Masih diproses, mohon tunggu...", ephemeral=True
                )
            except Exception:
                pass
            return False
        self._busy = True
        try:
            await interaction.response.defer(thinking=True)
        except Exception:
            try:
                await interaction.response.defer()
            except Exception:
                pass
        return True

    async def _on_toggle(self, interaction: discord.Interaction) -> None:
        if not await self._begin(interaction):
            return
        if not self._check_permission(interaction):
            await interaction.response.send_message(
                "❌ Anda tidak memiliki izin untuk mengubah pengaturan Nudge "
                "(diperlukan administrator atau manage_channels).",
                ephemeral=True,
            )
            self._busy = False
            return
        settings = self.store.get(self.channel_id)
        settings.enabled = not settings.enabled
        self._save_settings(self.channel_id, settings)
        self.btn_toggle.label = (
            "🔕 Matikan Nudge" if settings.enabled else "🔔 Nyalakan Nudge"
        )
        self.btn_toggle.style = (
            discord.ButtonStyle.danger
            if settings.enabled
            else discord.ButtonStyle.success
        )
        await interaction.response.edit_message(embed=self.build_embed(), view=self)
        await interaction.followup.send(
            f"✅ Nudge {'diaktifkan' if settings.enabled else 'dinonaktifkan'}.",
            ephemeral=True,
        )
        self._busy = False

    async def _on_save(self, interaction: discord.Interaction) -> None:
        if not await self._begin(interaction):
            return
        self._apply_runtime(self.store.get(self.channel_id))
        await interaction.response.edit_message(embed=self.build_embed(), view=self)
        await interaction.followup.send(
            "✅ Konfigurasi Nudge diperbarui untuk channel ini.", ephemeral=True
        )
        self._busy = False

    async def _on_cancel(self, interaction: discord.Interaction) -> None:
        if not await self._begin(interaction):
            return
        await interaction.response.edit_message(embed=self.build_embed(), view=self)
        await interaction.followup.send("❌ Dibatalkan.", ephemeral=True)
        self._busy = False

    async def _on_advanced(self, interaction: discord.Interaction) -> None:
        if not await self._begin(interaction):
            return
        await interaction.response.send_modal(NudgeAdvancedModal(self))
        self._busy = False

    async def on_timeout(self) -> None:
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
