from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import Any

import discord
import httpx

from core.bot import CharacterBot
from core.bridge_client import PerchanceBridgeClient
from core.card import baca_kartu_png
from core.config import (
    BRIDGE_STARTUP_WAIT_SECONDS,
    CHARACTERS_DIR,
    GROUP_RP_ENABLED,
    HISTORY_DIR,
    HTTP_TIMEOUT_SECONDS,
    PERCHANCE_API_URL,
    PERCHANCE_BEARER_TOKEN,
    PERCHANCE_CDP_URL,
    ensure_directories,
)
from core.group import RPGroupCoordinator
from core.nudge_settings import NudgeSettingsStore
from core.scene import SceneCoordinator
from core.health import classify_bridge_health
from core.logging_setup import setup_logging
from core.session import CharacterSession
from core.triggers import TriggerRegistry

logger = logging.getLogger(__name__)


async def _preflight(bridge: PerchanceBridgeClient) -> None:
    deadline = time.monotonic() + BRIDGE_STARTUP_WAIT_SECONDS
    ready = False
    last_detail = "belum dicek"
    while time.monotonic() < deadline:
        health = await bridge.health()
        info = classify_bridge_health(health)
        last_detail = info["detail"]
        if info["reachable"] and info["ready"]:
            logger.info(
                "[BRIDGE] siap: %s",
                health.get("backend", health) if isinstance(health, dict) else health,
                extra={
                    "event": "bridge_ready",
                    "status": info["state"],
                    "verified": info["verified"],
                },
            )
            ready = True
            break
        if info["reachable"]:
            logger.warning(
                "[BRIDGE] terhubung tetapi belum siap: %s",
                info["detail"],
                extra={
                    "event": "bridge_not_ready",
                    "status": info["state"],
                    "verified": info["verified"],
                },
            )
        await asyncio.sleep(2)

    if not ready:
        logger.warning(
            "[BRIDGE] Belum siap setelah %ss (%s). Bot tetap dimulai; "
            "pesan pertama bisa gagal.",
            BRIDGE_STARTUP_WAIT_SECONDS,
            last_detail,
        )

    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            res = await client.get(f"{PERCHANCE_CDP_URL}/json/version")
            if res.status_code == 200:
                logger.info("[CDP] Browser CDP aktif di %s", PERCHANCE_CDP_URL)
            else:
                logger.warning("[CDP] HTTP %s dari %s", res.status_code, PERCHANCE_CDP_URL)
    except httpx.HTTPError as exc:
        logger.warning("[CDP] Tidak bisa dihubungi (%s): %s", PERCHANCE_CDP_URL, exc)


def _load_entries() -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    if not CHARACTERS_DIR.is_dir():
        logger.error("Folder %s tidak ditemukan!", CHARACTERS_DIR)
        return entries

    for file_name in sorted(p.name for p in CHARACTERS_DIR.glob("*.png")):
        char_id = Path(file_name).stem
        png_path = CHARACTERS_DIR / file_name
        token_path = CHARACTERS_DIR / f"{char_id}.token"

        if not token_path.exists():
            logger.warning("[LEWATI] File %s.token tidak ditemukan untuk %s", char_id, file_name)
            continue

        try:
            token = token_path.read_text(encoding="utf-8").strip()
            card = baca_kartu_png(str(png_path))
        except Exception as exc:
            logger.error("[LEWATI] Gagal memuat %s: %s", file_name, exc)
            continue

        if not token:
            logger.warning("[LEWATI] Token kosong untuk %s", char_id)
            continue

        entries.append(
            {
                "char_id": char_id,
                "png_path": str(png_path),
                "token": token,
                "card": card,
            }
        )
    return entries


async def main() -> None:
    setup_logging()
    ensure_directories()

    entries = _load_entries()
    if not entries:
        logger.warning(
            "Tidak ada pasangan file .png dan .token yang valid di folder characters!"
        )
        return

    bridge = PerchanceBridgeClient(
        PERCHANCE_API_URL,
        api_key=PERCHANCE_BEARER_TOKEN,
        timeout=HTTP_TIMEOUT_SECONDS,
    )
    nudge_store = NudgeSettingsStore(HISTORY_DIR / "nudge_settings.json")
    group = RPGroupCoordinator(
        enabled=GROUP_RP_ENABLED,
        scene=SceneCoordinator(HISTORY_DIR / "scenes.json"),
        nudge_store=nudge_store,
    )

    try:
        await _preflight(bridge)

        intents = discord.Intents.default()
        intents.message_content = True

        all_base_names: list[str] = []
        for entry in entries:
            all_base_names.append(entry["char_id"])
            all_base_names.append(entry["card"]["name"])
        trigger_registry = TriggerRegistry(all_base_names)
        shared_turn_lock = asyncio.Lock()

        tasks = []
        for index, entry in enumerate(entries):
            char_id = entry["char_id"]
            card = entry["card"]
            session = CharacterSession(
                char_id=char_id,
                card=card,
                bridge=bridge,
                state_path=HISTORY_DIR / f"{char_id}_state.json",
            )
            base_triggers = [card["name"], char_id]
            bot = CharacterBot(
                char_id=char_id,
                card=card,
                png_path=entry["png_path"],
                base_triggers=base_triggers,
                bridge=bridge,
                session=session,
                trigger_registry=trigger_registry,
                group=group,
                is_primary=(index == 0),
                shared_turn_lock=shared_turn_lock,
                intents=intents,
            )
            if group is not None:
                group.register(bot)
            tasks.append(bot.start(entry["token"]))

        if group is not None:
            group.start_proactive()

        results = await asyncio.gather(*tasks, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                logger.error("[BOT ERROR] %s: %s", type(result).__name__, result)
    finally:
        if group is not None:
            await group.close()
        await bridge.tutup()
