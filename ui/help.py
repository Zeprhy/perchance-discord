from __future__ import annotations

import discord

from ui.formatter import get_embed_color


def build_help_embed() -> discord.Embed:
    embed = discord.Embed(
        title="Panduan Perintah Bot RP",
        description="**`!help`** — Menampilkan panduan fitur dan cara pakainya.\n\u200b",
        color=get_embed_color(),
    )

    embed.add_field(
        name="🛠️ Tools",
        value=(
            "**`!imagine`** — Buat ilustrasi kejadian & suasana RP saat ini\n"
            "**`!generate_image <prompt>`** — Generate gambar dari prompt bebas\n"
            "**`!sweep`** — Bersihkan chat Discord & ringkas memori (status tetap)\n"
            "**`!reset`** — Reset obrolan karakter terpilih tanpa hapus chat Discord\n"
            "**`!clear`** — Hapus semua chat & reset seluruh status karakter\n\u200b"
        ),
        inline=False,
    )

    embed.add_field(
        name="💬 Chat",
        value=(
            "**`!ooc <tanya>`** — Ngobrol di luar karakter (Out Of Character)\n"
            "**`!scene <lokasi | waktu | suasana>`** — Ubah/tampilkan scene adegan bersama per channel\n"
            "**`!event [random|<deskripsi>]`** — Tampilkan atau memicu event adegan bersama (karakter bereaksi)\n"
            "**`!timeskip <waktu>`** — Lompat waktu cerita (misal: besok pagi)\n"
            "**`!schedule [list|add|apply|remove]`** (alias **`!calendar`**) — "
            "Kelola jadwal/event cerita dan terapkan ke world_state\n"
            "**`!regenerate`** — Buat ulang balasan karakter terakhir\n"
            "**`!continue [arahan]`** — Lanjutkan balasan terakhir yang terpotong\n"
            "**`!edit <teks>`** — Ganti teks balasan karakter terakhir\n"
            "**`!vn on/off`** — Toggle tombol pilihan VN di balasan RP (default off)\n"
            "Tombol di balasan RP: **Regenerate**, **Lanjut**, **Imagine** "
            "(+ tombol pilihan saat `!vn on`)\n\u200b"
        ),
        inline=False,
    )

    embed.add_field(
        name="🎭 Character",
        value=(
            "**`!persona [nama | deskripsi]`** — Lihat atau ubah persona user\n"
            "**`!lang [id/en/jp]`** — Lihat atau ubah bahasa balasan karakter "
            "(default Indonesia)\n"
            "**`!profile [@karakter]`** — Kartu profil: status, HUD, affinity, dunia & memori\n"
            "**`!relationship [±N|nilai]`** (alias **`!affinity`**) — Lihat/ubah affinity, "
            "matriks antar karakter, dan buka scene khusus saat `Dekat`\n"
            "**`!outfit [pakaian]`** — Lihat atau ganti outfit karakter\n"
            "**`!mode [mode]`** — Lihat atau ganti mode peran karakter\n\u200b"
        ),
        inline=False,
    )

    embed.add_field(
        name="⚡ Action",
        value=(
            "*Arahkan ke karakter + opsional `prompt: ...`*\n"
            "*Contoh: `!hug @nama prompt: memeluk dengan hangat`*\n"
            "**Gift (affinity & mood naik):** `!hug`, `!give <hadiah>`, `!pat`, "
            "`!massage`, `!kiss`\n"
            "**Punishment (affinity & mood turun):** `!spank`, `!squeeze`, `!kick`\n\u200b"
        ),
        inline=False,
    )

    embed.add_field(
        name="📱 Interaksi",
        value=(
            "*Wajib mention karakter target, contoh: `!mind <@karakter>`*\n"
            "**`!mind <@karakter>`** (alias **`!peek`**) — Baca pikiran rahasia karakter; "
            "diproses di chat sementara lalu ditampilkan sebagai spoiler\n"
            "**`!text <@karakter> <pesan>`** — Chat HP/SMS singkat dengan tampilan HP\n"
            "**`!sleep <@karakter>`** — Ajak karakter tidur: ringkas memori, energi "
            "penuh, lanjut ke pagi baru\n\u200b"
        ),
        inline=False,
    )

    embed.add_field(
        name="🎲 Minigame",
        value=(
            "**`!tod <@karakter> [truth/dare]`** — Main Truth or Dare bersama karakter\n\u200b"
        ),
        inline=False,
    )

    embed.add_field(
        name="💞 Status & Dunia",
        value=(
            "**Affinity:** *Dingin → Canggung → Kenalan → Akrab → Dekat*; "
            "memengaruhi sikap karakter.\n"
            "**Mood:** berubah otomatis dari aksi Gift/Punishment dan saat energi rendah "
            "(*Ngantuk*).\n"
            "**Energi:** berkurang tiap interaksi; pulih lewat `!massage`, `!give`, "
            "dan `!sleep`.\n"
            "**Trust & Cemburu:** naik/turun dari aksi; cemburu terpicu saat kamu menyebut "
            "karakter lain.\n"
            "**World State:** `!scene` (lokasi, waktu, dan suasana adegan bersama per channel) dan `!timeskip` (waktu).\n"
            "**`!clear`** mereset seluruh status; **`!sweep`** dan **`!reset`** "
            "mempertahankannya."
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
