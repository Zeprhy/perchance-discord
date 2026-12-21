from __future__ import annotations

import discord

from commands.actions import handle_action_command
from commands.images import handle_generate_image, handle_imagine
from commands.nudge import handle_nudge_command
from commands.qol import (
    handle_event_command,
    handle_lang_command,
    handle_relationship_command,
    handle_schedule_command,
)
from commands.replies import handle_continue, handle_edit, handle_regenerate
from commands.roleplay import handle_customization_command, handle_roleplay_command
from commands.talkto import handle_talkto_command
from commands.special import (
    handle_mind_command,
    handle_sleep_command,
    handle_text_command,
    handle_tod_command,
    handle_vn_command,
)
from commands.session_commands import (
    handle_clear,
    handle_help,
    handle_persona,
    handle_profile,
    handle_reset,
    handle_sweep,
)

COMMAND_ALIASES = {
    "!regen": "!regenerate",
    "!ulang": "!regenerate",
    "!lanjut": "!continue",
}

# Command global yang boleh dieksekusi semua bot (reset massal) atau hanya responder.
GLOBAL_COMMANDS = {"!help", "!persona", "!clear", "!sweep", "!vn", "!lang"}
ALL_COMMANDS = GLOBAL_COMMANDS | {
    "!reset",
    "!profile",
    "!imagine",
    "!generate_image",
    "!ooc",
    "!timeskip",
    "!scene",
    "!outfit",
    "!mode",
    "!mind",
    "!peek",
    "!text",
    "!tod",
    "!sleep",
    "!regenerate",
    "!continue",
    "!edit",
    "!relationship",
    "!affinity",
    "!schedule",
    "!calendar",
    "!event",
    "!nudge",
    "!bicara",
    "!ajak",
}


async def handle_feature_command(
    bot,
    message: discord.Message,
    cmd: str,
    arg: str,
    user_name: str,
    user_persona: str,
    is_targeted: bool,
    is_responder: bool,
) -> bool:
    cmd = COMMAND_ALIASES.get(cmd, cmd)
    if cmd not in ALL_COMMANDS:
        return await handle_action_command(
            bot=bot,
            message=message,
            cmd=cmd,
            arg=arg,
            user_name=user_name,
            user_persona=user_persona,
            is_targeted=is_targeted,
            is_responder=is_responder,
        )

    if cmd == "!help":
        if is_responder:
            await handle_help(message)
        return True

    if cmd == "!persona":
        if is_responder:
            await handle_persona(message, arg, user_name, user_persona)
        return True

    if cmd == "!vn":
        if is_responder:
            await handle_vn_command(bot, message, arg, user_name, user_persona)
        return True

    if cmd == "!lang":
        if is_responder:
            await handle_lang_command(bot, message, arg, user_name, user_persona)
        return True

    # !clear dan !sweep berlaku untuk semua karakter di channel.
    if cmd == "!clear":
        await handle_clear(bot, message, respond=is_responder)
        return True

    if cmd == "!sweep":
        await handle_sweep(bot, message, user_name, respond=is_responder)
        return True

    # Command karakter hanya diproses oleh responder (target/primary).
    if not is_responder:
        return True

    if cmd == "!reset":
        await handle_reset(bot, message, user_name)
    elif cmd == "!profile":
        await handle_profile(bot, message, user_name, arg)
    elif cmd in {"!relationship", "!affinity"}:
        await handle_relationship_command(bot, message, arg, user_name, user_persona)
    elif cmd in {"!schedule", "!calendar"}:
        await handle_schedule_command(bot, message, arg, user_name, user_persona)
    elif cmd == "!event":
        await handle_event_command(bot, message, arg, user_name, user_persona)
    elif cmd == "!nudge":
        await handle_nudge_command(bot, message, cmd, arg, user_name, user_persona)
    elif cmd in {"!bicara", "!ajak"}:
        await handle_talkto_command(bot, message, cmd, arg, user_name, user_persona, is_targeted, is_responder)
    elif cmd in {"!mind", "!peek"}:
        await handle_mind_command(bot, message, cmd, arg, user_name, user_persona)
    elif cmd == "!text":
        await handle_text_command(bot, message, arg, user_name, user_persona)
    elif cmd == "!tod":
        await handle_tod_command(bot, message, arg, user_name, user_persona)
    elif cmd == "!sleep":
        await handle_sleep_command(bot, message, arg, user_name, user_persona)
    elif cmd == "!imagine":
        await handle_imagine(bot, message)
    elif cmd == "!generate_image":
        await handle_generate_image(bot, message, arg)
    elif cmd in {"!ooc", "!timeskip", "!scene"}:
        await handle_roleplay_command(bot, message, cmd, arg, user_name, user_persona)
    elif cmd in {"!outfit", "!mode"}:
        await handle_customization_command(bot, message, cmd, arg)
    elif cmd == "!regenerate":
        await handle_regenerate(bot, message, user_name, user_persona)
    elif cmd == "!continue":
        await handle_continue(bot, message, arg, user_name, user_persona)
    elif cmd == "!edit":
        await handle_edit(bot, message, arg, user_name, user_persona)

    return True
