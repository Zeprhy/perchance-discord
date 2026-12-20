"""Prompt Playground CLI — render & uji instruksi prompt tanpa Discord.

Pemakaian:
    python -m tools.prompt_playground --char "Rena Oomiya" --context file.txt --dry-run
    python -m tools.prompt_playground --char "Rena Oomiya" --send
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any

from core.bridge_client import PerchanceBridgeClient
from core.card import baca_kartu_png
from core.config import (
    CHARACTERS_DIR,
    DEFAULT_USER_NAME,
    DEFAULT_USER_PERSONA,
    HISTORY_DIR,
    HTTP_TIMEOUT_SECONDS,
    PERCHANCE_API_URL,
    PERCHANCE_BEARER_TOKEN,
)
from core.continuity import check_scene_continuity
from core.prompts import (
    load_character_prompt,
    load_global_system_prompt,
    load_user_persona,
    merge_character_prompt,
)
from core.rpg_state import build_roleplay_context, default_gameplay_state
from core.runtime_settings import (
    dialogue_length_instruction,
    get_language,
    language_instruction,
)

_UNSAFE_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _safe_char_id(name: str) -> str:
    stem = Path(str(name or "").strip()).stem
    cleaned = _UNSAFE_CHARS.sub(" ", stem)
    cleaned = " ".join(cleaned.split()).strip(" .")
    return cleaned or "character"


def resolve_character(
    char: str, *, characters_dir: Path | None = None
) -> dict[str, Any]:
    """Cari kartu .png karakter; bila tidak ada, pakai kartu sintetis minimal."""
    base = Path(characters_dir) if characters_dir is not None else Path(CHARACTERS_DIR)
    safe = _safe_char_id(char)
    png_path: Path | None = None
    if base.is_dir():
        exact = base / f"{safe}.png"
        if exact.is_file():
            png_path = exact
        else:
            for candidate in sorted(base.glob("*.png")):
                if candidate.stem.casefold() == safe.casefold():
                    png_path = candidate
                    break
    if png_path is not None:
        try:
            card = baca_kartu_png(str(png_path))
            return {
                "char_id": png_path.stem,
                "char_name": card.get("name") or png_path.stem,
                "card": card,
                "png_path": str(png_path),
            }
        except Exception:
            pass
    card = {
        "name": safe,
        "description": "",
        "personality": "",
        "scenario": "",
        "first_mes": "",
        "mes_example": "",
        "lorebook": [],
    }
    return {
        "char_id": safe,
        "char_name": safe,
        "card": card,
        "png_path": str(png_path) if png_path else "",
    }


def load_state(
    char_id: str, *, history_dir: Path | None = None
) -> dict[str, Any]:
    """Muat state gameplay dari history/<char_id>_state.json bila ada."""
    base = Path(history_dir) if history_dir is not None else Path(HISTORY_DIR)
    path = base / f"{char_id}_state.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default_gameplay_state()
    if not isinstance(data, dict):
        return default_gameplay_state()
    return data


def build_prompt_bundle(
    *,
    char_id: str,
    char_name: str,
    user_name: str,
    user_persona: str,
    state: dict[str, Any],
    context_text: str = "",
    extra_instruction: str = "",
) -> dict[str, str]:
    """Susun seluruh komponen prompt dan instruksi akhir berurutan."""
    global_prompt = load_global_system_prompt(
        char_name=char_name, user_name=user_name
    )
    overlay_obj = load_character_prompt(
        char_id, char_name=char_name, user_name=user_name
    )
    overlay_text = overlay_obj.text
    effective_prompt = merge_character_prompt(global_prompt, overlay_obj)
    roleplay_context = build_roleplay_context(
        state, user_name=user_name, char_name=char_name
    )
    continuity_warning = check_scene_continuity(
        state, char_name=char_name, char_id=char_id
    ).warning_text()
    dialogue_instruction = dialogue_length_instruction()
    language_instruction_text = (
        language_instruction() if get_language() != "id" else ""
    )
    context_clean = (context_text or "").strip()

    parts = [
        (extra_instruction or "").strip(),
        language_instruction_text,
        dialogue_instruction,
        overlay_text,
        continuity_warning,
        roleplay_context,
        context_clean,
    ]
    final_instruction = "\n\n".join(part for part in parts if part)
    return {
        "global_prompt": global_prompt,
        "overlay": overlay_text,
        "effective_prompt": effective_prompt,
        "roleplay_context": roleplay_context,
        "continuity_warning": continuity_warning,
        "dialogue_instruction": dialogue_instruction,
        "final_instruction": final_instruction,
        "context": context_clean,
    }


def render_bundle(bundle: dict[str, str]) -> str:
    """Format bundle prompt menjadi teks yang mudah dibaca/diff."""
    sections = [
        ("GLOBAL PROMPT", bundle.get("global_prompt", "")),
        ("OVERLAY KARAKTER", bundle.get("overlay", "")),
        ("EFFECTIVE PROMPT", bundle.get("effective_prompt", "")),
        ("ROLEPLAY CONTEXT", bundle.get("roleplay_context", "")),
        ("CONTINUITY WARNING", bundle.get("continuity_warning", "")),
        ("DIALOGUE INSTRUCTION", bundle.get("dialogue_instruction", "")),
        ("CONTEXT", bundle.get("context", "")),
        ("FINAL INSTRUCTION", bundle.get("final_instruction", "")),
    ]
    blocks: list[str] = []
    for title, body in sections:
        blocks.append(f"=== {title} ===\n{(body or '').strip()}")
    return "\n\n".join(blocks).strip() + "\n"


def _create_bridge() -> PerchanceBridgeClient:
    return PerchanceBridgeClient(
        PERCHANCE_API_URL,
        api_key=PERCHANCE_BEARER_TOKEN,
        timeout=HTTP_TIMEOUT_SECONDS,
    )


async def _send_to_bridge(
    character: dict[str, Any],
    bundle: dict[str, str],
    *,
    user_name: str,
    user_persona: str,
    message: str,
) -> str:
    from core.session import CharacterSession

    bridge = _create_bridge()
    char_id = character["char_id"]
    char_name = character["char_name"]
    state_path = Path(HISTORY_DIR) / f"{char_id}_state.json"
    session = CharacterSession(
        char_id=char_id,
        card=character["card"],
        bridge=bridge,
        state_path=state_path,
    )
    try:
        await session.ensure_ready(user_name, user_persona)
        chat_id = session.chat_id
        if not chat_id:
            raise RuntimeError("Chat ID tidak tersedia setelah ensure_ready.")
        await bridge.kirim_pesan(chat_id, user_name, message)
        return await bridge.generate_balasan(
            chat_id, char_name, extra_instruction=bundle["final_instruction"]
        )
    finally:
        await bridge.tutup()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prompt Playground CLI.")
    parser.add_argument("--char", required=True, help="Nama karakter / file .png")
    parser.add_argument("--context", help="File teks konteks tambahan")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Hanya render prompt tanpa menghubungi bridge",
    )
    parser.add_argument(
        "--send", action="store_true", help="Kirim prompt ke bridge untuk generate"
    )
    parser.add_argument(
        "--yes", action="store_true", help="Lewati konfirmasi saat --send"
    )
    parser.add_argument("--user-name", default="", help="Nama user")
    parser.add_argument("--user-persona", default="", help="Persona user")
    parser.add_argument(
        "--message", default="", help="Pesan user untuk mode --send"
    )
    args = parser.parse_args(argv)

    context_text = ""
    if args.context:
        try:
            context_text = Path(args.context).read_text(encoding="utf-8")
        except OSError as exc:
            print(f"Gagal membaca file konteks: {exc}", file=sys.stderr)
            return 2

    character = resolve_character(args.char)
    default_name, default_persona = load_user_persona(
        DEFAULT_USER_NAME, DEFAULT_USER_PERSONA
    )
    user_name = args.user_name or default_name
    user_persona = args.user_persona or default_persona
    state = load_state(character["char_id"])
    bundle = build_prompt_bundle(
        char_id=character["char_id"],
        char_name=character["char_name"],
        user_name=user_name,
        user_persona=user_persona,
        state=state,
        context_text=context_text,
    )
    print(render_bundle(bundle), end="")

    if args.dry_run or not args.send:
        return 0
    if not args.yes:
        try:
            answer = input("Kirim ke bridge untuk generate? [y/N] ").strip().lower()
        except EOFError:
            answer = ""
        if answer not in {"y", "yes"}:
            print("Dibatalkan.")
            return 0
    message = args.message or "Halo, aku ingin menguji prompt ini."
    try:
        reply = asyncio.run(
            _send_to_bridge(
                character,
                bundle,
                user_name=user_name,
                user_persona=user_persona,
                message=message,
            )
        )
    except Exception as exc:
        print(f"Gagal generate via bridge: {exc}", file=sys.stderr)
        return 1
    print("\n=== BALASAN ===\n" + reply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
