"""Command !nudge: buka GUI pengaturan Nudge per-channel."""
from __future__ import annotations

from core.nudge_settings import NudgeSettingsStore
from ui.nudge_view import NudgeView


async def handle_nudge_command(bot, message, cmd: str, arg: str, user_name: str, user_persona: str) -> None:
    """Buka NudgeView (GUI pengaturan interaksi otomatis) untuk channel ini."""
    group = getattr(bot, "group", None)
    store = getattr(group, "nudge_store", None)
    if store is None:
        store = NudgeSettingsStore(state_path=None)

    view = NudgeView(
        store,
        message.channel.id,
        coordinator=group,
        global_proactive_enabled=getattr(group, "_global_proactive_enabled", None),
    )
    embed = view.build_embed()
    await message.reply(
        content="⚙️ Pengaturan Nudge — gunakan tombol dan select menu di bawah untuk mengatur "
        "interaksi otomatis karakter per-channel.",
        embed=embed,
        view=view,
    )
