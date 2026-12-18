from __future__ import annotations

import discord

from ui.formatter import get_embed_color


def build_help_embed() -> discord.Embed:
    embed = discord.Embed(
        title="Panduan Perintah Bot RP",
        description="**`!help`** — Menampilkan daftar semua fitur dan kegunaannya.\n\u200b",
        color=get_embed_color(),
    )

    embed.add_field(
        name="🛠️ Tools",
        value=(
            "**`!imagine`** — Gambar otomatis kejadian & suasana saat ini\n"
            "**`!generate_image <prompt>`** — Generate gambar custom dari prompt\n"
            "**`!sweep`** — Bersihkan chat Discord & ringkas memori semua karakter\n"
            "**`!reset`** — Reset obrolan karakter terpilih tanpa hapus chat Discord\n"
            "**`!clear`** — Hapus seluruh chat Discord & reset semua karakter\n\u200b"
        ),
        inline=False,
    )

    embed.add_field(
        name="💬 Chat",
        value=(
            "**`!ooc <tanya>`** — Ngobrol di luar karakter (Out Of Character)\n"
            "**`!scene <latar>`** — Ubah lokasi atau suasana cerita\n"
            "**`!timeskip <waktu>`** — Lompat waktu cerita (misal *besok pagi*)\n"
            "**`!regenerate`** — Buat ulang balasan karakter terakhir\n"
            "**`!continue [arahan]`** — Lanjutkan balasan terakhir yang terpotong\n"
            "**`!edit <teks>`** — Ganti teks balasan karakter terakhir\n\u200b"
        ),
        inline=False,
    )

    embed.add_field(
        name="🎭 Character",
        value=(
            "**`!persona [nama | deskripsi]`** — Lihat atau ubah persona user\n"
            "**`!profile`** — Lihat profil karakter, trigger & status memori\n\u200b"
        ),
        inline=False,
    )

    embed.add_field(
        name="⚡ Action",
        value=(
            "*Arahkan ke karakter + `[prompt: ...]` (opsional)*\n"
            "*Contoh: `!hug @nama prompt: memeluk di area punggung`*\n"
            "**Gift:** `!hug`, `!give <hadiah>`, `!pat`, `!massage`, `!kiss`\n"
            "**Punishment:** `!spank`, `!squeeze`, `!kick`"
        ),
        inline=False,
    )

    embed.add_field(
        name="💞 Affinity & World State",
        value=(
            "Gift menaikkan **Affinity**, Punishment menurunkannya "
            "(*Dingin → Canggung → Kenalan → Akrab → Dekat*).\n"
            "**`!scene <latar>`** memperbarui lokasi & suasana dunia.\n"
            "**`!timeskip <waktu>`** memperbarui waktu dunia.\n"
            "Tombol di balasan RP: **🔄 Regenerate**, **▶️ Lanjut**, **🖼️ Imagine**.\n"
            "**`!profile`** menampilkan **Affinity** & **World State**.\n"
            "**`!clear`** mereset affinity & world state; **`!sweep`** mempertahankannya.\u200b"
        ),
        inline=False,
    )

    embed.set_footer(
        text=(
            "Tips: mention/reply karakter untuk memilih; tanpa mention = karakter utama. "
            "Trigger nama juga bisa dipakai untuk aksi RP. Karakter lain di channel saling "
            "menyadari dan bisa bereaksi bila namanya disebut."
        )
    )
    return embed
