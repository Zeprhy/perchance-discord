from __future__ import annotations

import re
from typing import Iterable, Optional

LEADING_MENTION_RE = re.compile(r"^(?:<@!?\d+>\s*)+", flags=re.IGNORECASE)


def choose_responder(
    *,
    is_self_primary: bool,
    is_dm: bool,
    self_id: int,
    bot_mention_ids: Iterable[int],
    ref_author_id: Optional[int] = None,
    ref_is_bot: bool = False,
) -> bool:
    """Tentukan satu bot yang boleh merespons UI command.

    Semua bot menerima pesan yang sama, sehingga aturan ini harus deterministik:
    - DM: bot yang menerima DM selalu responder.
    - Ada mention bot: hanya bot dengan ID terkecil di antara yang di-mention.
    - Reply ke pesan bot: hanya bot penulis pesan yang di-reply.
    - Selain itu: karakter utama (primary).
    """
    if is_dm:
        return True

    mentions = [int(mid) for mid in bot_mention_ids]
    if mentions:
        return self_id == min(mentions)

    if ref_is_bot and ref_author_id is not None:
        return self_id == ref_author_id

    return is_self_primary


def parse_command(content: str) -> Optional[tuple[str, str]]:
    """Ambil (command, arg) dari pesan yang boleh diawali mention.

    Mention di awal diabaikan agar `!clear` tetap terbaca oleh semua bot walau
    user menulis `<@bot> !clear`. Mention di dalam argumen (misal target aksi)
    tidak diubah.
    """
    text = LEADING_MENTION_RE.sub("", (content or "").strip()).strip()
    if not text.startswith("!"):
        return None
    cmd_name, _, cmd_arg = text.partition(" ")
    return cmd_name.lower(), cmd_arg.strip()
