from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any, Callable, Optional, Sequence, Union

from core.bridge_client import PerchanceBridgeClient
from core.config import (
    HTTP_TIMEOUT_SECONDS,
    PERCHANCE_API_URL,
    PERCHANCE_BEARER_TOKEN,
)

POSITIONS = ("before", "after")


class LoreEditorError(RuntimeError):
    """Kesalahan input/operasi pada CLI editor lorebook."""


def normalize_keys(raw: Union[str, Sequence[str], None]) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        candidates = raw.split(",")
    else:
        candidates = list(raw)
    keys: list[str] = []
    for item in candidates:
        key = " ".join(str(item).split()).strip()
        if key and key not in keys:
            keys.append(key)
    return keys


def match_character(characters: list[dict[str, Any]], query: str) -> dict[str, Any]:
    text = (query or "").strip()
    if not text:
        raise LoreEditorError("--char wajib diisi (nama atau id karakter remote)")
    if not characters:
        raise LoreEditorError(
            "belum ada karakter remote di bridge; jalankan bot sekali agar karakter tersinkron"
        )

    exact_id = [char for char in characters if str(char.get("id", "")) == text]
    if len(exact_id) == 1:
        return exact_id[0]

    lowered = text.casefold()
    exact_name = [
        char
        for char in characters
        if str(char.get("name", "")).strip().casefold() == lowered
    ]
    if len(exact_name) == 1:
        return exact_name[0]
    if len(exact_name) > 1:
        ids = ", ".join(str(char.get("id", "?")) for char in exact_name)
        raise LoreEditorError(f"nama karakter '{text}' ambigu: {ids}")

    partial = [
        char
        for char in characters
        if lowered in str(char.get("name", "")).casefold()
    ]
    if len(partial) == 1:
        return partial[0]
    if len(partial) > 1:
        ids = ", ".join(str(char.get("id", "?")) for char in partial)
        raise LoreEditorError(f"nama karakter '{text}' ambigu: {ids}")

    available = ", ".join(
        f"{char.get('name', '?')} ({char.get('id', '?')})" for char in characters
    )
    raise LoreEditorError(f"karakter '{text}' tidak ditemukan. Tersedia: {available}")


def format_lore_entry(item: dict[str, Any]) -> str:
    status = "on" if item.get("enabled", True) else "off"
    keys = ", ".join(str(key) for key in item.get("keys", []) or []) or "-"
    comment = str(item.get("comment") or "").strip()
    header = (
        f"- {item.get('id', '?')} [{status}] prio={item.get('priority', 0)} "
        f"pos={item.get('position', 'before')} keys=[{keys}]"
    )
    if comment:
        header += f" ({comment})"
    return f"{header}\n  {str(item.get('content', '')).strip()}"


class LoreEditor:
    def __init__(self, client: Any) -> None:
        self.client = client

    async def resolve_character(self, query: str) -> dict[str, Any]:
        characters = await self.client.daftar_karakter()
        return match_character(characters, query)

    async def list_entries(
        self, query: Optional[str] = None
    ) -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
        if query:
            character = await self.resolve_character(query)
            items = await self.client.ambil_lore(str(character["id"]))
            return [(character, list(items or []))]

        characters = await self.client.daftar_karakter()
        result: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
        for character in characters:
            items = await self.client.ambil_lore(str(character.get("id", "")))
            result.append((character, list(items or [])))
        return result

    async def add(
        self,
        char_query: str,
        *,
        keys: Union[str, Sequence[str]],
        content: str,
        position: str = "before",
        priority: int = 0,
        enabled: bool = True,
        comment: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        clean_keys = normalize_keys(keys)
        if not clean_keys:
            raise LoreEditorError("minimal satu kata kunci (--keys) diperlukan")
        clean_content = (content or "").strip()
        if not clean_content:
            raise LoreEditorError("--content tidak boleh kosong")
        if position not in POSITIONS:
            raise LoreEditorError("--position harus 'before' atau 'after'")
        character = await self.resolve_character(char_query)
        item = await self.client.buat_lore(
            str(character["id"]),
            keys=clean_keys,
            content=clean_content,
            position=position,
            priority=int(priority),
            enabled=bool(enabled),
            comment=(comment or "").strip(),
        )
        return character, item if isinstance(item, dict) else {}

    async def edit(
        self,
        lore_id: str,
        *,
        keys: Union[str, Sequence[str], None] = None,
        content: Optional[str] = None,
        position: Optional[str] = None,
        priority: Optional[int] = None,
        enabled: Optional[bool] = None,
        comment: Optional[str] = None,
    ) -> dict[str, Any]:
        lore_id = (lore_id or "").strip()
        if not lore_id:
            raise LoreEditorError("--lore-id wajib diisi")
        payload: dict[str, Any] = {}
        if keys is not None:
            clean_keys = normalize_keys(keys)
            if not clean_keys:
                raise LoreEditorError("minimal satu kata kunci (--keys) diperlukan")
            payload["keys"] = clean_keys
        if content is not None:
            clean_content = content.strip()
            if not clean_content:
                raise LoreEditorError("--content tidak boleh kosong")
            payload["content"] = clean_content
        if position is not None:
            if position not in POSITIONS:
                raise LoreEditorError("--position harus 'before' atau 'after'")
            payload["position"] = position
        if priority is not None:
            payload["priority"] = int(priority)
        if enabled is not None:
            payload["enabled"] = bool(enabled)
        if comment is not None:
            payload["comment"] = comment.strip()
        if not payload:
            raise LoreEditorError(
                "tidak ada perubahan; isi minimal satu opsi (--keys/--content/--position/"
                "--priority/--comment/--enable/--disable)"
            )
        item = await self.client.patch_lore(lore_id, payload)
        return item if isinstance(item, dict) else {}

    async def delete(self, lore_id: str) -> None:
        clean_id = (lore_id or "").strip()
        if not clean_id:
            raise LoreEditorError("--lore-id wajib diisi")
        await self.client.hapus_lore(clean_id)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tools.lore_editor",
        description="Editor lorebook karakter remote lewat REST API bridge.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    list_parser = subparsers.add_parser("list", help="tampilkan entri lorebook")
    list_parser.add_argument("--char", help="nama atau id karakter remote")
    list_parser.add_argument("--json", action="store_true", help="cetak JSON")

    add_parser = subparsers.add_parser("add", help="tambah entri lorebook")
    add_parser.add_argument("--char", required=True, help="nama atau id karakter remote")
    add_parser.add_argument("--keys", required=True, help="kata kunci dipisah koma")
    add_parser.add_argument("--content", required=True, help="isi entri lore")
    add_parser.add_argument("--position", choices=POSITIONS, default="before")
    add_parser.add_argument("--priority", type=int, default=0)
    add_parser.add_argument("--comment", default="")
    add_parser.add_argument("--disabled", action="store_true", help="simpan nonaktif")

    edit_parser = subparsers.add_parser("edit", help="ubah sebagian entri lorebook")
    edit_parser.add_argument("--lore-id", required=True, help="id entri lore")
    edit_parser.add_argument("--keys", help="kata kunci baru dipisah koma")
    edit_parser.add_argument("--content", help="isi baru")
    edit_parser.add_argument("--position", choices=POSITIONS)
    edit_parser.add_argument("--priority", type=int)
    edit_parser.add_argument("--comment")
    toggle = edit_parser.add_mutually_exclusive_group()
    toggle.add_argument("--enable", dest="enabled", action="store_true", default=None)
    toggle.add_argument("--disable", dest="enabled", action="store_false", default=None)

    delete_parser = subparsers.add_parser("delete", help="hapus entri lorebook")
    delete_parser.add_argument("--lore-id", required=True, help="id entri lore")
    delete_parser.add_argument("--yes", action="store_true", help="lewati konfirmasi")

    return parser


async def run_command(
    args: argparse.Namespace,
    client: Any,
    input_fn: Callable[[str], str],
    emit: Callable[[str], None],
) -> int:
    editor = LoreEditor(client)

    if args.command == "list":
        entries = await editor.list_entries(args.char)
        if args.json:
            payload = [
                {"character": character, "lore": items}
                for character, items in entries
            ]
            emit(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        if not entries:
            emit("Belum ada karakter remote di bridge.")
            return 0
        for character, items in entries:
            emit(
                f"{character.get('name', '?')} ({character.get('id', '?')}) "
                f"— {len(items)} entri"
            )
            if not items:
                emit("  (kosong)")
                continue
            for item in items:
                emit(format_lore_entry(item))
        return 0

    if args.command == "add":
        character, item = await editor.add(
            args.char,
            keys=args.keys,
            content=args.content,
            position=args.position,
            priority=args.priority,
            enabled=not args.disabled,
            comment=args.comment,
        )
        emit(
            f"Lore ditambahkan ke {character.get('name', '?')} "
            f"({character.get('id', '?')}): {item.get('id', '?')}"
        )
        return 0

    if args.command == "edit":
        item = await editor.edit(
            args.lore_id,
            keys=args.keys,
            content=args.content,
            position=args.position,
            priority=args.priority,
            enabled=args.enabled,
            comment=args.comment,
        )
        emit(f"Lore diperbarui: {item.get('id', args.lore_id)}")
        return 0

    if args.command == "delete":
        if not args.yes:
            answer = input_fn(f"Hapus lore {args.lore_id}? [y/N] ")
            if answer.strip().lower() not in {"y", "ya", "yes"}:
                emit("Dibatalkan.")
                return 1
        await editor.delete(args.lore_id)
        emit(f"Lore dihapus: {args.lore_id}")
        return 0

    raise LoreEditorError(f"perintah tidak dikenal: {args.command}")


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    client: Optional[Any] = None,
    input_fn: Callable[[str], str] = input,
    emit: Callable[[str], None] = print,
) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        return int(exc.code or 0)

    async def _run() -> int:
        owned = client is None
        active_client = client or PerchanceBridgeClient(
            PERCHANCE_API_URL,
            api_key=PERCHANCE_BEARER_TOKEN,
            timeout=HTTP_TIMEOUT_SECONDS,
        )
        try:
            return await run_command(args, active_client, input_fn, emit)
        finally:
            if owned:
                await active_client.tutup()

    try:
        return asyncio.run(_run())
    except LoreEditorError as exc:
        emit(f"Error: {exc}")
        return 1
    except Exception as exc:  # koneksi/HTTP error dari bridge
        emit(f"Error: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
