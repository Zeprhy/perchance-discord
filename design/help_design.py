import discord
from .rp_formatter import load_style_config


def build_help_embed() -> discord.Embed:
    cfg = load_style_config()
    try:
        color_val = int(cfg.get("embed_color", "2b2d31").lstrip("#"), 16)
    except ValueError:
        color_val = 0x2B2D31

    embed = discord.Embed(
        title="Panduan Perintah Bot RP",
        description="**`!help`** — Menampilkan daftar semua fitur dan kegunaannya.\n\u200b",
        color=color_val,
    )

    embed.add_field(
        name="🛠️ Tools",
        value=(
            "**`!imagine`** — Gambar otomatis kejadian & suasana saat ini\n"
            "**`!generate_image <prompt>`** — Generate gambar custom dari prompt\n"
            "**`!sweep`** — Bersihkan chat Discord, memori AI tetap ada\n"
            "**`!reset`** — Reset obrolan AI tanpa hapus chat Discord\n"
            "**`!clear`** — Hapus seluruh chat Discord & reset memori AI\n\u200b"
        ),
        inline=False,
    )

    embed.add_field(
        name="💬 Chat",
        value=(
            "**`!ooc <tanya>`** — Ngobrol di luar karakter (Out Of Character)\n"
            "**`!scene <latar>`** — Ubah lokasi atau suasana cerita\n"
            "**`!timeskip <waktu>`** — Lompat waktu cerita (misal *besok pagi*)\n\u200b"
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

    embed.set_footer(text="Tips: Panggil karakter dengan @mention, reply, atau kata di Trigger.txt")
    return embed