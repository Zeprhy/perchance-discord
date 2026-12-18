from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

from PIL import Image


def _decode_metadata(png_path: str) -> dict[str, Any]:
    with Image.open(png_path) as img:
        img.load()
        raw_b64 = img.info.get("chara") or img.info.get("ccv3")

    if not raw_b64:
        raise ValueError(f"File {png_path} tidak memiliki metadata kartu karakter!")

    if isinstance(raw_b64, bytes):
        raw_b64 = raw_b64.decode("utf-8")
    raw_b64 = raw_b64.strip()

    if raw_b64.startswith("{"):
        raw_json = raw_b64
    else:
        raw_json = base64.b64decode(raw_b64).decode("utf-8")

    card = json.loads(raw_json)
    if not isinstance(card, dict):
        raise ValueError(f"Metadata kartu {png_path} tidak valid!")
    return card


def baca_kartu_png(png_path: str) -> dict[str, Any]:
    card = _decode_metadata(png_path)
    data = card.get("data", card)
    if not isinstance(data, dict):
        data = card

    lore_entries = []
    book = data.get("character_book") or {}
    for entry in book.get("entries", []):
        if entry.get("enabled", True):
            keys = [str(k).strip().lower() for k in entry.get("keys", []) if str(k).strip()]
            content = entry.get("content", "")
            if keys and content:
                lore_entries.append({"keys": keys, "content": content})

    return {
        "name": data.get("name", "Karakter"),
        "description": data.get("description", ""),
        "personality": data.get("personality", ""),
        "scenario": data.get("scenario", ""),
        "first_mes": data.get("first_mes", ""),
        "mes_example": data.get("mes_example", ""),
        "lorebook": lore_entries,
    }


def card_hash(card: dict[str, Any]) -> str:
    payload = json.dumps(card, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def ganti_placeholder(teks: str, char_name: str, user_name: str) -> str:
    return (
        teks.replace("{{char}}", char_name)
        .replace("{{Char}}", char_name)
        .replace("{{user}}", user_name)
        .replace("{{User}}", user_name)
        .replace("<START>", "\n[Contoh Dialog]\n")
    )


def susun_instruction(card: dict[str, Any], user_name: str, user_persona: str) -> str:
    char_name = card["name"]
    bagian: list[str] = []

    if card.get("personality"):
        bagian.append(f"Kepribadian: {card['personality']}")
    if card.get("scenario"):
        bagian.append(f"Skenario Saat Ini:\n{card['scenario']}")
    if user_persona:
        bagian.append(f"Lawan bicara kamu adalah {user_name} ({user_persona}).")
    else:
        bagian.append(f"Lawan bicara kamu adalah {user_name}.")
    if card.get("mes_example"):
        bagian.append(f"Contoh Gaya Bicara:\n{card['mes_example']}")

    return ganti_placeholder("\n\n".join(bagian), char_name, user_name)


def siapkan_semua_lore(card: dict[str, Any], user_name: str) -> list[dict[str, Any]]:
    char_name = card["name"]
    hasil: list[dict[str, Any]] = []
    for entry in card.get("lorebook", []):
        sig = "|".join(sorted(entry["keys"])) + "::" + entry["content"]
        hasil.append(
            {
                "sig": sig,
                "keys": entry["keys"],
                "content": ganti_placeholder(entry["content"], char_name, user_name),
                "position": "before",
            }
        )
    return hasil
