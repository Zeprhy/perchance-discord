import re
from pathlib import Path
import discord

DESIGN_DIR = Path(__file__).resolve().parent
STYLE_PATH = DESIGN_DIR / "style.txt"

# Menangkap dialog di dalam tanda kutip (termasuk jika LLM terlanjur membungkus dengan **)
DIALOG_RE = re.compile(r'(?:\*\*)?[“"]([^"\n”]+)[”"](?:\*\*)?')


def load_style_config() -> dict[str, str]:
    cfg = {"mode": "blockquote", "embed_color": "2b2d31"}
    if not STYLE_PATH.exists():
        return cfg

    for line in STYLE_PATH.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, val = stripped.split("=", 1)
        cfg[key.strip().lower()] = val.strip().lower()
    return cfg


def parse_rp_segments(raw_text: str) -> list[tuple[str, str]]:
    """Memecah balasan menjadi list [('action'|'dialog', teks)]."""
    text = raw_text.strip()
    if not text:
        return []

    segments: list[tuple[str, str]] = []
    pos = 0

    for match in DIALOG_RE.finditer(text):
        before = text[pos:match.start()].strip()
        if before:
            for line in before.splitlines():
                clean_act = line.strip().strip("*").strip()
                if clean_act:
                    segments.append(("action", clean_act))

        dialog_text = match.group(1).strip()
        if dialog_text:
            segments.append(("dialog", dialog_text))

        pos = match.end()

    tail = text[pos:].strip()
    if tail:
        for line in tail.splitlines():
            clean_act = line.strip().strip("*").strip()
            if clean_act:
                segments.append(("action", clean_act))

    return segments


def _chunk_lines(lines: list[str], max_len: int) -> list[str]:
    chunks: list[str] = []
    current = ""
    for line in lines:
        add = f"{line}\n"
        if len(current) + len(add) > max_len:
            if current.strip():
                chunks.append(current.strip())
            if len(line) > max_len:
                for i in range(0, len(line), max_len):
                    chunks.append(line[i:i + max_len])
                current = ""
            else:
                current = add
        else:
            current += add
    if current.strip():
        chunks.append(current.strip())
    return chunks or [""]


def format_rp_lines(raw_text: str, mode: str) -> list[str]:
    segments = parse_rp_segments(raw_text)
    if not segments:
        return [raw_text.strip()]

    lines: list[str] = []
    for kind, content in segments:
        if mode == "ansi":
            if kind == "action":
                # Abu-abu redup (dark theme)
                lines.append(f"\u001b[0;30m*{content}*\u001b[0m")
            else:
                # Putih terang + bold
                lines.append(f'\u001b[1;37m"{content}"\u001b[0m')
        elif mode == "plain":
            if kind == "action":
                lines.append(f"*{content}*")
            else:
                lines.append(f'**"{content}"**')
        else:
            # blockquote & embed
            if kind == "action":
                lines.append(f"> *{content}*")
            else:
                lines.append(f'**"{content}"**')

    return lines


async def send_formatted_reply(message: discord.Message, raw_text: str) -> None:
    cfg = load_style_config()
    mode = cfg.get("mode", "blockquote")

    # Jika jawaban OOC murni (diawali OOC), kirim normal tanpa format RP
    if re.match(r"^\(?\[?OOC\b", raw_text.strip(), flags=re.IGNORECASE):
        for chunk in _chunk_lines(raw_text.strip().splitlines(), 1950):
            await message.reply(chunk)
        return

    lines = format_rp_lines(raw_text, mode)

    if mode == "embed":
        try:
            color_val = int(cfg.get("embed_color", "2b2d31").lstrip("#"), 16)
        except ValueError:
            color_val = 0x2B2D31

        for chunk in _chunk_lines(lines, 3900):
            embed = discord.Embed(description=chunk, color=color_val)
            await message.reply(embed=embed)
        return

    if mode == "ansi":
        for chunk in _chunk_lines(lines, 1900):
            await message.reply(f"```ansi\n{chunk}\n```")
        return

    # mode blockquote / plain
    for chunk in _chunk_lines(lines, 1950):
        await message.reply(chunk)