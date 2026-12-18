from __future__ import annotations

import asyncio
import json
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest

import core.bot as bot_module
import core.bridge_client as bridge_module
import core.runtime_settings as runtime_settings
from commands.router import ALL_COMMANDS, GLOBAL_COMMANDS
from commands.special import handle_vn_command
from core.bot import CharacterBot
from core.bridge_client import PerchanceBridgeClient
from core.vn_choices import MAX_VN_CHOICES, VNChoice, parse_vn_choices
from ui.phone import build_phone_embed
from ui.views import RPResponseView


def test_parse_vn_choices_bernomor_dengan_heading_dan_body_bersih():
    raw = (
        "Seika menatapmu lalu tersenyum tipis.\n\n"
        "[Pilihan]\n"
        "1. Tersenyum balik\n"
        "2. Mengangguk pelan\n"
        "3. Beranjak pergi"
    )
    body, choices = parse_vn_choices(raw)
    assert body == "Seika menatapmu lalu tersenyum tipis."
    assert [c.text for c in choices] == [
        "Tersenyum balik",
        "Mengangguk pelan",
        "Beranjak pergi",
    ]
    assert [c.label for c in choices] == [c.text for c in choices]


def test_parse_vn_choices_huruf_sekuensial_tanpa_heading():
    raw = "*Seika menunggu jawabanmu.*\n\nA. Mendekat\nB. Diam saja\nC. Melambaikan tangan"
    body, choices = parse_vn_choices(raw)
    assert body == "*Seika menunggu jawabanmu.*"
    assert [c.text for c in choices] == [
        "Mendekat",
        "Diam saja",
        "Melambaikan tangan",
    ]


def test_parse_vn_choices_heading_bold_dan_bullet():
    raw = "Adegan selesai.\n\n**Pilihan:**\n- Pergi ke taman\n- Pulang ke rumah"
    body, choices = parse_vn_choices(raw)
    assert body == "Adegan selesai."
    assert [c.text for c in choices] == ["Pergi ke taman", "Pulang ke rumah"]


def test_parse_vn_choices_tidak_mengubah_daftar_biasa():
    raw = "Langkah:\n1. Satu\n3. Tiga"
    body, choices = parse_vn_choices(raw)
    assert body == raw
    assert choices == []


def test_parse_vn_choices_overflow_mempertahankan_opsi_sisa_di_body():
    raw = "Aksi:\n[Pilihan]\n1. Satu\n2. Dua\n3. Tiga"
    body, choices = parse_vn_choices(raw, max_choices=2)
    assert [c.text for c in choices] == ["Satu", "Dua"]
    assert "Aksi:" in body
    assert "3. Tiga" in body
    assert "1. Satu" not in body and "2. Dua" not in body


def test_parse_vn_choices_hanya_opsi_memberi_fallback_body():
    body, choices = parse_vn_choices("[Pilihan]\n1. Senyum\n2. Diam")
    assert body == "*Pilih salah satu aksi di bawah.*"
    assert [c.text for c in choices] == ["Senyum", "Diam"]


def test_parse_vn_choices_memotong_label_panjang():
    raw = "[Pilihan]\n1. " + ("x" * 120) + "\n2. Opsi pendek"
    _, choices = parse_vn_choices(raw)
    assert len(choices[0].label) <= 80
    assert choices[0].label.endswith("…")
    assert len(choices[0].text) == 120


def test_runtime_settings_vn_default_off_dan_persist(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime_settings, "SETTINGS_PATH", tmp_path / "runtime.json")
    monkeypatch.setattr(runtime_settings, "VN_ENABLED_DEFAULT", False)
    assert runtime_settings.is_vn_enabled() is False
    assert runtime_settings.set_vn_enabled(True) is True
    assert runtime_settings.is_vn_enabled() is True
    assert '"vn_enabled": true' in (tmp_path / "runtime.json").read_text(encoding="utf-8")
    runtime_settings.set_vn_enabled(False)
    assert runtime_settings.is_vn_enabled() is False


def test_runtime_settings_dialogue_length_default_dan_validasi(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime_settings, "SETTINGS_PATH", tmp_path / "runtime.json")
    monkeypatch.setattr(runtime_settings, "RP_DIALOGUE_LENGTH_DEFAULT", "medium")
    assert runtime_settings.get_dialogue_length() == "medium"
    assert runtime_settings.set_dialogue_length(" Long ") == "long"
    assert runtime_settings.get_dialogue_length() == "long"
    assert runtime_settings.set_dialogue_length("entah") == "medium"
    assert runtime_settings.get_dialogue_length() == "medium"
    assert (
        '"dialogue_length": "medium"'
        in (tmp_path / "runtime.json").read_text(encoding="utf-8")
    )


def test_dialogue_length_instruction_mengikuti_pilihan(monkeypatch):
    monkeypatch.setattr(runtime_settings, "RP_DIALOGUE_LENGTH_DEFAULT", "medium")
    short = runtime_settings.dialogue_length_instruction("short")
    medium = runtime_settings.dialogue_length_instruction("medium")
    long = runtime_settings.dialogue_length_instruction("long")
    assert "PENDEK" in short
    assert "SEDANG" in medium
    assert "PANJANG" in long
    assert len({short, medium, long}) == 3
    assert runtime_settings.dialogue_length_instruction("tidak-valid") == medium


def test_gui_roleplay_preview_mencakup_semua_panjang():
    from tools.monitor import DIALOGUE_PREVIEWS

    assert set(DIALOGUE_PREVIEWS) == set(runtime_settings.DIALOGUE_LENGTHS)
    assert all(DIALOGUE_PREVIEWS[length].strip() for length in DIALOGUE_PREVIEWS)


class FakeReplyMessage:
    def __init__(self):
        self.replies = []

    async def reply(self, content=None, **kwargs):
        self.replies.append((content, kwargs))


async def test_handle_vn_command_status_dan_toggle(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime_settings, "SETTINGS_PATH", tmp_path / "runtime.json")
    monkeypatch.setattr(runtime_settings, "VN_ENABLED_DEFAULT", False)
    message = FakeReplyMessage()

    await handle_vn_command(None, message, "", "Ayu", "")
    assert "OFF" in message.replies[-1][0]

    await handle_vn_command(None, message, "on", "Ayu", "")
    assert "diaktifkan" in message.replies[-1][0]
    assert runtime_settings.is_vn_enabled() is True

    await handle_vn_command(None, message, "", "Ayu", "")
    assert "ON" in message.replies[-1][0]

    await handle_vn_command(None, message, "off", "Ayu", "")
    assert "dimatikan" in message.replies[-1][0]
    assert runtime_settings.is_vn_enabled() is False

    await handle_vn_command(None, message, "entah", "Ayu", "")
    assert "Format" in message.replies[-1][0]


def test_router_memuat_command_vn_global():
    assert "!vn" in ALL_COMMANDS
    assert "!vn" in GLOBAL_COMMANDS


def test_rp_response_view_budget_baris_dan_jumlah_tombol():
    choices = [
        VNChoice(text=f"Pilihan {i}", label=f"Pilihan {i}")
        for i in range(1, 26)
    ]
    view = RPResponseView(SimpleNamespace(), choices=choices)
    assert len(view.children) <= 25
    rows: dict[int, list] = {}
    for child in view.children:
        rows.setdefault(child.row, []).append(child)
    assert sorted(rows) == [0, 1, 2, 3, 4]
    assert [c.label for c in rows[0]] == ["Regenerate", "Lanjut", "Imagine"]
    assert all(len(rows[row]) <= 5 for row in range(1, 5))
    vn_buttons = [
        c for c in view.children if (c.custom_id or "").startswith("vn_choice_")
    ]
    assert len(vn_buttons) == MAX_VN_CHOICES == 20


class FakeInteractionResponse:
    def __init__(self):
        self.deferred = None
        self.messages = []

    async def defer(self, thinking=False):
        self.deferred = thinking

    async def send_message(self, content=None, **kwargs):
        self.messages.append((content, kwargs))


class FakeInteraction:
    def __init__(self, user_id=42, channel_id=7):
        self.user = SimpleNamespace(id=user_id, bot=False)
        self.channel = SimpleNamespace(id=channel_id)
        self.response = FakeInteractionResponse()
        self.edited = []

    async def edit_original_response(self, content=None):
        self.edited.append(content)


class FakeTargetMessage:
    def __init__(self, channel_id=7):
        self.id = 99
        self.channel = SimpleNamespace(id=channel_id)
        self.edits = []

    async def edit(self, **kwargs):
        self.edits.append(kwargs)
        return self


class ChoiceBot:
    def __init__(self):
        self.calls = []

    async def kirim_dan_balas(self, message, prompt_text, user_name, user_persona, **kwargs):
        self.calls.append((message, prompt_text, user_name, user_persona, kwargs))
        return "lanjut"


async def test_klik_tombol_pilihan_hanya_user_valid_dan_kirim_ke_rp():
    bot = ChoiceBot()
    view = RPResponseView(
        bot,
        choices=[VNChoice(text="Dekati dia", label="Dekati dia")],
        invoker_id=42,
    )
    target = FakeTargetMessage(channel_id=7)
    view.attach_message(target)
    button = next(
        child for child in view.children if child.custom_id == "vn_choice_0"
    )

    wrong = FakeInteraction(user_id=99, channel_id=7)
    await button.callback(wrong)
    assert bot.calls == []
    assert wrong.response.messages
    assert button.disabled is False

    valid = FakeInteraction(user_id=42, channel_id=7)
    await button.callback(valid)
    assert len(bot.calls) == 1
    message, prompt, _name, _persona, kwargs = bot.calls[0]
    assert message is target
    assert prompt == "Dekati dia"
    assert kwargs["format_rp"] is True
    assert kwargs["invoker_id"] == 42
    assert button.disabled is True
    assert target.edits
    assert valid.edited == ["✅ Pilihan dikirim."]


class FakeTyping:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class FakeSentMessage:
    def __init__(self, content=None, **kwargs):
        self.content = content
        self.kwargs = kwargs
        self.view = kwargs.get("view")
        self.edits = []
        self.deleted = False

    async def edit(self, content=None, **kwargs):
        self.edits.append(content)
        self.content = content

    async def delete(self):
        self.deleted = True


class FakeChannel:
    def __init__(self):
        self.id = 777

    def typing(self):
        return FakeTyping()


class FakeMessage:
    def __init__(self):
        self.id = 888
        self.channel = FakeChannel()
        self.author = SimpleNamespace(id=42)
        self.replies = []

    async def reply(self, content=None, **kwargs):
        sent = FakeSentMessage(content, **kwargs)
        self.replies.append(sent)
        return sent


class FakeSession:
    async def ensure_ready(self, user_name, user_persona):
        return "chat_1"


class VNStreamingBridge:
    handles_transient_retry = False

    def __init__(self, reply):
        self.reply = reply
        self.prompts = []
        self.extra_instructions = []

    async def kirim_pesan(self, chat_id, user_name, prompt_text):
        self.prompts.append((chat_id, user_name, prompt_text))

    async def generate_balasan_stream(
        self, chat_id, char_name, extra_instruction="", on_token=None
    ):
        self.extra_instructions.append(extra_instruction)
        if on_token is not None:
            await on_token("[[Seika]]: ")
            await on_token(self.reply)
        return self.reply


def _make_bot(bridge):
    bot = object.__new__(CharacterBot)
    bot.card = {"name": "Seika"}
    bot.bridge = bridge
    bot.session = FakeSession()
    bot.group = None
    bot.turn_lock = asyncio.Lock()
    bot._last_reply_messages = {}
    bot._active_views = {}
    return bot


async def test_kirim_dan_balas_vn_on_mengubah_opsi_jadi_tombol_dan_bersihkan_body(monkeypatch):
    monkeypatch.setattr(bot_module, "is_vn_enabled", lambda: True)
    bridge = VNStreamingBridge(
        "Seika menatapmu.\n\n[Pilihan]\n1. Tersenyum\n2. Pergi"
    )
    bot = _make_bot(bridge)
    message = FakeMessage()

    result = await CharacterBot.kirim_dan_balas(
        bot, message, "Halo Seika", "Ayu", ""
    )

    assert result == "Seika menatapmu."
    assert "VN" in bridge.extra_instructions[-1] or "Pilihan" in bridge.extra_instructions[-1]
    final = message.replies[-1]
    assert "Seika menatapmu." in final.content
    assert "Tersenyum" not in final.content
    assert "Pergi" not in final.content
    view = final.kwargs["view"]
    vn_buttons = [
        child for child in view.children if (child.custom_id or "").startswith("vn_choice_")
    ]
    assert [b.label for b in vn_buttons] == ["Tersenyum", "Pergi"]


async def test_kirim_dan_balas_vn_off_membiarkan_opsi_sebagai_teks(monkeypatch):
    monkeypatch.setattr(bot_module, "is_vn_enabled", lambda: False)
    bridge = VNStreamingBridge(
        "Seika menatapmu.\n\n[Pilihan]\n1. Tersenyum\n2. Pergi"
    )
    bot = _make_bot(bridge)
    message = FakeMessage()

    await CharacterBot.kirim_dan_balas(bot, message, "Halo Seika", "Ayu", "")

    final = message.replies[-1]
    assert "1. Tersenyum" in final.content
    assert "2. Pergi" in final.content
    view = final.kwargs["view"]
    assert not any(
        (child.custom_id or "").startswith("vn_choice_") for child in view.children
    )
    assert "Pilihan" not in bridge.extra_instructions[-1]


class RetryPreviewBridge:
    handles_transient_retry = True

    def __init__(self):
        self.prompts = []

    async def kirim_pesan(self, chat_id, user_name, prompt_text):
        self.prompts.append((chat_id, user_name, prompt_text))

    async def generate_balasan_stream(
        self,
        chat_id,
        char_name,
        extra_instruction="",
        on_token=None,
        on_retry=None,
    ):
        if on_token is not None:
            await on_token("Parsial...")
        if on_retry is not None:
            await on_retry()
        if on_token is not None:
            await on_token("Halo")
            await on_token(" baru")
        return "Halo baru"


async def test_stream_retry_mereset_preview_dan_tidak_mengirim_pesan_user_dobel():
    bridge = RetryPreviewBridge()
    bot = _make_bot(bridge)
    message = FakeMessage()

    result = await CharacterBot.kirim_dan_balas(
        bot, message, "Halo Seika", "Ayu", ""
    )

    assert result == "Halo baru"
    assert len(bridge.prompts) == 1
    previews = [m for m in message.replies if "mention_author" in m.kwargs]
    assert previews and all(m.deleted for m in previews)
    final = message.replies[-1]
    assert "Halo baru" in final.content
    assert "Parsial" not in final.content


def _stream_response(events, status=200):
    raw = "".join(f"data: {json.dumps(e)}\n\n" for e in events)
    return httpx.Response(
        status,
        text=raw,
        headers={"content-type": "text/event-stream"},
    )


async def test_bridge_stream_retry_setelah_token_parsial_dan_error_navigasi(monkeypatch):
    monkeypatch.setattr(bridge_module, "TRANSIENT_RETRY_DELAYS", (0.0, 0.0, 0.0))
    stream_calls = 0
    tokens = []
    retries = 0

    async def on_token(text):
        tokens.append(text)

    async def on_retry():
        nonlocal retries
        retries += 1
        tokens.clear()

    def handler(request):
        nonlocal stream_calls
        if request.method == "GET" and request.url.path == "/v1/chats/chat_1/messages":
            return httpx.Response(
                200, json=[{"id": "m0", "role": "user", "content": "halo"}]
            )
        if request.method == "POST" and request.url.path.endswith("/generate/stream"):
            stream_calls += 1
            if stream_calls == 1:
                return _stream_response(
                    [
                        {"type": "token", "text": "parsial"},
                        {
                            "type": "error",
                            "detail": (
                                "generation failed: Page.evaluate: Execution context "
                                "was destroyed, most likely because of a navigation."
                            ),
                            "code": "generation_failed",
                        },
                    ]
                )
            return _stream_response(
                [
                    {"type": "token", "text": "Halo"},
                    {"type": "done", "messages": [{"content": "Halo akhir"}]},
                ]
            )
        return httpx.Response(404)

    client = PerchanceBridgeClient(
        "http://bridge.test", timeout=5.0, transport=httpx.MockTransport(handler)
    )
    try:
        result = await client.generate_balasan_stream(
            "chat_1", "Seika", on_token=on_token, on_retry=on_retry
        )
    finally:
        await client.tutup()

    assert result == "Halo akhir"
    assert stream_calls == 2
    assert retries == 1
    assert tokens == ["Halo"]


async def test_bridge_stream_tidak_retry_error_non_transient(monkeypatch):
    monkeypatch.setattr(bridge_module, "TRANSIENT_RETRY_DELAYS", (0.0, 0.0, 0.0))
    stream_calls = 0

    def handler(request):
        nonlocal stream_calls
        if request.method == "GET":
            return httpx.Response(200, json=[{"id": "m0"}])
        stream_calls += 1
        return httpx.Response(400, json={"detail": "bad request"})

    client = PerchanceBridgeClient(
        "http://bridge.test", timeout=5.0, transport=httpx.MockTransport(handler)
    )
    try:
        with pytest.raises(httpx.HTTPStatusError) as exc_info:
            await client.generate_balasan_stream("chat_1", "Seika")
    finally:
        await client.tutup()

    assert exc_info.value.response.status_code == 400
    assert stream_calls == 1


async def test_bridge_stream_putus_koneksi_memakai_balasan_tersimpan(monkeypatch):
    monkeypatch.setattr(bridge_module, "TRANSIENT_RETRY_DELAYS", (0.0, 0.0, 0.0))
    get_calls = 0
    stream_calls = 0

    def handler(request):
        nonlocal get_calls, stream_calls
        if request.method == "GET":
            get_calls += 1
            if get_calls == 1:
                return httpx.Response(200, json=[{"id": "m0", "role": "user"}])
            return httpx.Response(
                200,
                json=[
                    {"id": "m0", "role": "user", "content": "halo"},
                    {"id": "m1", "role": "assistant", "content": "Balasan tersimpan"},
                ],
            )
        stream_calls += 1
        raise httpx.ReadError("putus")

    client = PerchanceBridgeClient(
        "http://bridge.test", timeout=5.0, transport=httpx.MockTransport(handler)
    )
    try:
        result = await client.generate_balasan_stream("chat_1", "Seika")
    finally:
        await client.tutup()

    assert result == "Balasan tersimpan"
    assert stream_calls == 1


def test_phone_embed_polished_avatar_dan_truncation_aman():
    now = datetime(2026, 1, 2, 3, 4)
    embed = build_phone_embed(
        "Seika",
        "Ayu",
        "Halo " * 200,
        "[[Seika]]: " + ("x" * 2200),
        color=0x123456,
        now=now,
        avatar_url="https://example.com/seika.png",
    )
    assert embed.title == "📱 Seika"
    assert embed.color.value == 0x123456
    assert embed.footer.text == "Phone / SMS Mode"
    assert embed.thumbnail.url == "https://example.com/seika.png"
    assert "Online" in embed.description
    assert "03:04" in embed.description
    assert "[[" not in embed.description
    assert "…" in embed.description
    assert len(embed.description) < 2500
