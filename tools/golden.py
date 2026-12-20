"""Offline golden-master regression suite untuk prompt/context rendering.

Snapshot dibuat dari prompt default repo (bukan file runtime lokal) agar
deterministik lintas deployment. Mode live hanya aktif dengan RUN_LIVE_GOLDEN=1.
"""
from __future__ import annotations

import difflib
import json
import os
from pathlib import Path
from typing import Any
from unittest.mock import patch

from core.prompts import (
    DEFAULT_GLOBAL_SYSTEM_PROMPT,
    CharacterPrompt,
    replace_placeholders,
)
from core.runtime_settings import DIALOGUE_LENGTH_INSTRUCTIONS, LANGUAGE_INSTRUCTIONS
from tools import prompt_playground


def live_enabled() -> bool:
    return os.environ.get("RUN_LIVE_GOLDEN", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }


def _load_case(case_path: Path) -> dict[str, Any]:
    data = json.loads(Path(case_path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"case.json harus berupa objek: {case_path}")
    return data


def render_case(case_path: Path) -> str:
    """Render prompt deterministik untuk satu ``case.json`` tanpa akses jaringan."""
    case = _load_case(case_path)
    char_id = str(case.get("char_id") or "character")
    char_name = str(case.get("char_name") or char_id)
    user_name = str(case.get("user_name") or "User")
    user_persona = str(case.get("user_persona") or "")
    state = case.get("state")
    if not isinstance(state, dict):
        state = {}
    context_text = str(case.get("context_text") or "")
    extra_instruction = str(case.get("extra_instruction") or "")
    dialogue = str(case.get("dialogue_length") or "medium")
    if dialogue not in DIALOGUE_LENGTH_INSTRUCTIONS:
        dialogue = "medium"

    def _default_global(char_name: str = "", user_name: str = "") -> str:
        content = DEFAULT_GLOBAL_SYSTEM_PROMPT.replace(
            "{{language_rules}}", LANGUAGE_INSTRUCTIONS["id"]
        )
        return replace_placeholders(
            content,
            char_name=char_name,
            user_name=user_name,
        )

    def _no_overlay(*args: Any, **kwargs: Any) -> CharacterPrompt:
        return CharacterPrompt()

    with (
        patch.object(prompt_playground, "load_global_system_prompt", _default_global),
        patch.object(prompt_playground, "load_character_prompt", _no_overlay),
        patch.object(prompt_playground, "get_language", lambda: "id"),
        patch.object(
            prompt_playground,
            "dialogue_length_instruction",
            lambda: DIALOGUE_LENGTH_INSTRUCTIONS[dialogue],
        ),
    ):
        bundle = prompt_playground.build_prompt_bundle(
            char_id=char_id,
            char_name=char_name,
            user_name=user_name,
            user_persona=user_persona,
            state=state,
            context_text=context_text,
            extra_instruction=extra_instruction,
        )
    return prompt_playground.render_bundle(bundle)


def run_case(case_path: Path, expected_path: Path) -> tuple[bool, str]:
    """Bandingkan hasil render dengan snapshot; kembalikan (ok, unified_diff)."""
    actual = render_case(case_path)
    try:
        expected = Path(expected_path).read_text(encoding="utf-8")
    except OSError as exc:
        return False, f"Gagal membaca expected: {exc}"
    if actual == expected:
        return True, ""
    diff = "".join(
        difflib.unified_diff(
            expected.splitlines(keepends=True),
            actual.splitlines(keepends=True),
            fromfile=str(expected_path),
            tofile=f"render:{case_path}",
        )
    )
    return False, diff
