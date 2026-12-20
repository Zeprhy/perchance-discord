"""Generator template karakter (overlay prompt + baris trigger).

Pemakaian:
    python -m tools.gen_character --name "Rena Oomiya" --archetype tsundere

File `.png` dan `.token` karakter tetap disiapkan manual.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

ARCHETYPES: dict[str, dict[str, str]] = {
    "tsundere": {
        "label": "Tsundere",
        "prompt": (
            "Kamu memiliki sifat tsundere: mudah malu dan sering menyangkal "
            "perasaanmu kepada {{user}}, tetapi sebenarnya sangat peduli pada "
            "{{char}}. Bicaralah dengan nada menantang namun hangat saat "
            "berinteraksi dengan {{user}}."
        ),
    },
    "yandere": {
        "label": "Yandere",
        "prompt": (
            "Kamu memiliki sifat yandere: sangat posesif dan obsesif terhadap "
            "{{user}}, rela melakukan apa pun untuk menjaga {{user}} tetap "
            "dekat dengan {{char}}. Tunjukkan kasih sayang yang intens namun "
            "tetap bisa mengontrol diri dalam batas roleplay."
        ),
    },
    "kuudere": {
        "label": "Kuudere",
        "prompt": (
            "Kamu memiliki sifat kuudere: tenang, dingin, dan jarang "
            "menunjukkan emosi kepada {{user}}. Meski tampak datar, {{char}} "
            "sebenarnya memperhatikan dan peduli dengan cara yang halus."
        ),
    },
    "dandere": {
        "label": "Dandere",
        "prompt": (
            "Kamu memiliki sifat dandere: pemalu, pendiam, dan mudah gugup "
            "saat berbicara dengan {{user}}. {{char}} sering ragu-ragu, tetapi "
            "lambat laun makin terbuka dan tulus kepada {{user}}."
        ),
    },
}

_INVALID_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_name(name: str) -> str:
    """Bersihkan nama karakter agar aman dipakai sebagai nama file."""
    cleaned = _INVALID_NAME_CHARS.sub(" ", name or "")
    cleaned = " ".join(cleaned.split())
    cleaned = cleaned.strip(" .")
    if not cleaned:
        raise ValueError("Nama karakter tidak boleh kosong.")
    return cleaned


def _trigger_exists(text: str, safe_name: str) -> bool:
    prefix = f"{safe_name.lower()} ="
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.lower().startswith(prefix):
            return True
    return False


def generate_character(
    name: str,
    archetype: str,
    *,
    base_dir: Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Buat overlay prompt dan baris trigger untuk satu karakter."""
    archetype_key = (archetype or "").strip().lower()
    if archetype_key not in ARCHETYPES:
        valid = ", ".join(ARCHETYPES)
        raise ValueError(f"Arketipe tidak dikenal: {archetype!r}. Pilih: {valid}")

    safe_name = sanitize_name(name)
    root = Path(base_dir) if base_dir is not None else Path.cwd()
    overlay_dir = root / "behaviour" / "CharacterPrompt"
    trigger_path = root / "behaviour" / "Trigger.txt"
    overlay_path = overlay_dir / f"{safe_name}.txt"

    overlay_dir.mkdir(parents=True, exist_ok=True)
    if overlay_path.exists() and not force:
        overlay_status = "skipped"
    else:
        spec = ARCHETYPES[archetype_key]
        header = f"# Overlay {spec['label']} untuk {safe_name}\n"
        overlay_path.write_text(header + spec["prompt"] + "\n", encoding="utf-8")
        overlay_status = "created" if not force else "overwritten"

    trigger_path.parent.mkdir(parents=True, exist_ok=True)
    existing = trigger_path.read_text(encoding="utf-8") if trigger_path.exists() else ""
    if _trigger_exists(existing, safe_name):
        trigger_status = "skipped"
    else:
        addition = f"{safe_name} = {safe_name.lower()}\n"
        if existing and not existing.endswith("\n"):
            existing += "\n"
        trigger_path.write_text(existing + addition, encoding="utf-8")
        trigger_status = "appended"

    return {
        "char_id": safe_name,
        "overlay_path": str(overlay_path),
        "trigger_path": str(trigger_path),
        "overlay_status": overlay_status,
        "trigger_status": trigger_status,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generator template karakter.")
    parser.add_argument("--name", required=True, help="Nama karakter")
    parser.add_argument(
        "--archetype",
        required=True,
        choices=sorted(ARCHETYPES),
        help="Arketipe karakter",
    )
    parser.add_argument(
        "--force", action="store_true", help="Timpa overlay yang sudah ada"
    )
    args = parser.parse_args(argv)
    try:
        result = generate_character(args.name, args.archetype, force=args.force)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(f"char_id: {result['char_id']}")
    print(f"overlay: {result['overlay_path']} ({result['overlay_status']})")
    print(f"trigger: {result['trigger_path']} ({result['trigger_status']})")
    print("Catatan: file .png dan .token tetap disiapkan manual di characters/.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
