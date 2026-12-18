import asyncio
import re
from types import SimpleNamespace

import pytest

from commands.router import ALL_COMMANDS
from commands.session_commands import handle_profile
from commands.special import (
    handle_mind_command,
    handle_sleep_command,
    handle_text_command,
    handle_tod_command,
)
from commands.targeting import require_target_mention, strip_target_mention
from core.bot import CharacterBot
from core.rpg_state import apply_sleep_effects, default_gameplay_state
from core.session import CharacterSession
from ui.help import build_help_embed
from ui.phone import build_phone_embed

CARD = {
    "name": "Seika",
    "description": "Teman {{user}}.",
    "personality": "Ramah",
    "scenario": "Di ruang kelas",
    "first_mes": "Halo {{user}}!",
    "lorebook": [],
}


class FakeBridge:
    def __init__(self):
        self.calls = []
        self.characters = {}
        self.chats = {}
        self.messages = {}
        self.generate_queue = []
        self._seq = {"char": 0, "chat": 0, "lore": 0, "msg": 0}

    def _next_id(self, prefix):
        self._seq[prefix] += 1
        return f"{prefix}_{self._seq[prefix]}"

    def _append_message(self, chat_id, role, content, speaker=None):
        messages = self.messages.setdefault(chat_id, [])
        message = {
            "id": self._next_id("msg"),
            "seq": len(messages) + 1,
            "role": role,
            "speaker": speaker or "",
            "content": content,
        }
        messages.append(message)
        return message

    async def buat_karakter(self, payload):
        char_id = self._next_id("char")
        self.characters[char_id] = {"payload": payload, "lore": []}
        self.calls.append(("buat_karakter", char_id))
        return char_id

    async def patch_karakter(self, char_id, payload):
        self.characters[char_id]["payload"] = payload
        self.calls.append(("patch_karakter", char_id))

    async def hapus_karakter(self, char_id):
        self.characters.pop(char_id, None)
        self.calls.append(("hapus_karakter", char_id))

    async def ambil_lore(self, char_id):
        return []

    async def tambah_lore(self, char_id, items):
        self.characters[char_id]["lore"].extend(items)

    async def hapus_lore(self, lore_id):
        pass

    async def buat_chat(
        self, char_id, title, user_name, settings=None, include_greetings=True
    ):
        if char_id not in self.characters:
            raise AssertionError("character missing")
        chat_id = self._next_id("chat")
        self.chats[chat_id] = {
            "id": chat_id,
            "character_ids": [char_id],
            "title": title,
            "user_name": user_name,
            "settings": dict(settings or {}),
            "memory": "",
        }
        self.messages[chat_id] = []
        self.calls.append(("buat_chat", chat_id, title, include_greetings))
        return chat_id

    async def ambil_chat(self, chat_id):
        chat = self.chats.get(chat_id)
        return dict(chat) if chat else None

    async def daftar_pesan(self, chat_id, limit=200):
        return [dict(m) for m in self.messages.get(chat_id, [])[-limit:]]

    async def kirim_pesan(self, chat_id, user_name, teks_user):
        if chat_id not in self.chats:
            raise AssertionError("chat missing")
        self.calls.append(("kirim_pesan", chat_id, teks_user))
        self._append_message(chat_id, "user", teks_user, user_name)

    async def kirim_pesan_mentah(self, chat_id, role, content, speaker=None):
        self.calls.append(("kirim_pesan_mentah", chat_id, content))
        return self._append_message(chat_id, role, content, speaker)

    async def generate_balasan(self, chat_id, char_name, extra_instruction=""):
        if chat_id not in self.chats:
            raise AssertionError("chat missing")
        self.calls.append(("generate_balasan", chat_id, extra_instruction))
        reply = (
            self.generate_queue.pop(0)
            if self.generate_queue
            else f"balasan {self._seq['msg'] + 1}"
        )
        self._append_message(chat_id, "assistant", reply, char_name)
        return reply

    async def hapus_chat(self, chat_id):
        self.calls.append(("hapus_chat", chat_id))
        self.chats.pop(chat_id, None)
        self.messages.pop(chat_id, None)

    async def ambil_pesan_terakhir(self, chat_id, limit=6):
        return [dict(m) for m in self.messages.get(chat_id, [])[-limit:]]

    async def ambil_memori(self, chat_id):
        chat = self.chats.get(chat_id)
        return chat["memory"] if chat else ""

    async def ambil_dan_ringkas_memori(self, chat_id):
        self.calls.append(("ringkas_memori", chat_id))
        chat = self.chats.get(chat_id)
        if chat is not None:
            chat["memory"] = "Ringkasan hari ini"
            return chat["memory"]
        return ""

    async def patch_chat(self, chat_id, payload):
        chat = self.chats[chat_id]
        chat.update(payload)
        self.calls.append(("patch_chat", chat_id, payload))

    async def simpan_pengaturan_chat(self, chat_id, settings):
        self.chats[chat_id]["settings"] = dict(settings)

    async def simpan_memori(self, chat_id, memory_text):
        self.chats[chat_id]["memory"] = memory_text

    async def ambil_pengaturan(self, chat_id):
        return self.chats[chat_id]["settings"]


class FakeTyping:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class FakeChannel:
    def __init__(self):
        self.id = 42

    def typing(self):
        return FakeTyping()


class FakeMessage:
    def __init__(self):
        self.id = 100
        self.channel = FakeChannel()
        self.replies = []
        self.mentions = []

    async def reply(self, content=None, **kwargs):
        sent = SimpleNamespace(id=len(self.replies) + 1, content=content, **kwargs)
        self.replies.append((content, kwargs))
        return sent


def _make_bot(tmp_path, bridge=None, char_id="seika"):
    bridge = bridge or FakeBridge()
    card = {**CARD, "name": "Seika" if char_id == "seika" else char_id}
    session = CharacterSession(
        char_id=char_id,
        card=card,
        bridge=bridge,
        state_path=tmp_path / f"{char_id}_state.json",
    )
    bot = object.__new__(CharacterBot)
    bot.char_id = char_id
    bot.card = card
    bot.bridge = bridge
    bot.session = session
    bot.turn_lock = asyncio.Lock()
    bot._last_reply_messages = {}
    bot._active_views = {}
    bot._connection = SimpleNamespace(user=SimpleNamespace(id=123))
    bot.group = None
    bot.trigger_names = [card["name"]]
    return bot, bridge


def test_target_mention_helper():
    assert strip_target_mention("<@123> halo") == (123, "halo")
    assert strip_target_mention("<@!456>") == (456, "")
    assert strip_target_mention("halo") == (None, "halo")


async def test_target_mention_wajib_untuk_command_interaksi(tmp_path):
    bot, bridge = _make_bot(tmp_path)
    message = FakeMessage()

    for handler in (
        lambda m: handle_mind_command(bot, m, "!mind", "", "Ayu", ""),
        lambda m: handle_text_command(bot, m, "", "Ayu", ""),
        lambda m: handle_tod_command(bot, m, "", "Ayu", ""),
        lambda m: handle_sleep_command(bot, m, "", "Ayu", ""),
    ):
        msg = FakeMessage()
        await handler(msg)
        assert len(msg.replies) == 1
        assert "Targetkan ke karakter" in msg.replies[0][0]
    assert bridge.chats == {}

    msg_wrong = FakeMessage()
    ok, rest = await require_target_mention(
        bot, msg_wrong, "<@999>", "!mind @karakter"
    )
    assert ok is False
    assert rest == ""
    assert "bukan karakter ini" in msg_wrong.replies[0][0]


async def test_mind_dan_peek_pakai_temporary_chat_lalu_dihapus(tmp_path):
    bot, bridge = _make_bot(tmp_path)
    bridge.generate_queue = ["Aku sebenarnya cemburu.", "Aku cuma berpura-pura tenang."]

    msg1 = FakeMessage()
    await handle_mind_command(bot, msg1, "!mind", "<@123>", "Ayu", "")
    main_chat = bot.session.chat_id
    assert main_chat in bridge.chats
    assert len(bridge.chats) == 1
    assert bridge.messages[main_chat] == []
    temp_chats = [c for c in bridge.calls if c[0] == "buat_chat"]
    assert temp_chats and temp_chats[-1][1] != main_chat
    assert temp_chats[-1][2].startswith("Discord-Seika")
    assert temp_chats[-1][3] is False
    deleted = [c[1] for c in bridge.calls if c[0] == "hapus_chat"]
    assert deleted and deleted[-1] != main_chat
    content = msg1.replies[-1][0]
    assert "Pikiran Seika" in content
    assert "||Aku sebenarnya cemburu.||" in content

    msg2 = FakeMessage()
    await handle_mind_command(bot, msg2, "!peek", "<@123>", "Ayu", "")
    assert len(bridge.chats) == 1
    assert "||Aku cuma berpura-pura tenang.||" in msg2.replies[-1][0]


async def test_mind_tetap_menghapus_temporary_chat_saat_generate_gagal(tmp_path):
    bot, bridge = _make_bot(tmp_path)

    async def boom(*args, **kwargs):
        raise RuntimeError("rusak")

    bridge.generate_balasan = boom
    message = FakeMessage()
    await handle_mind_command(bot, message, "!mind", "<@123>", "Ayu", "")

    assert len(bridge.chats) == 1
    assert message.replies
    assert "Gagal memproses" in message.replies[-1][0]
    assert any(call[0] == "hapus_chat" for call in bridge.calls)


async def test_text_menampilkan_phone_ui_dan_memakai_chat_utama(tmp_path):
    bot, bridge = _make_bot(tmp_path)
    bridge.generate_queue = ["[[Seika]]: Hai juga! Aku baik."]
    message = FakeMessage()

    await handle_text_command(bot, message, "<@123> halo, apa kabar?", "Ayu", "")

    assert len(message.replies) == 1
    content, kwargs = message.replies[0]
    assert content is None
    embed = kwargs["embed"]
    assert embed.title == "📱 Seika"
    assert "Online" in embed.description
    assert re.search(r"\d{2}:\d{2}", embed.description)
    assert "halo, apa kabar?" in embed.description
    assert "Hai juga! Aku baik." in embed.description
    assert "[[" not in embed.description
    assert embed.footer.text == "Phone / SMS Mode"

    main_chat = bot.session.chat_id
    assert [m["role"] for m in bridge.messages[main_chat]] == ["user", "assistant"]
    assert bridge.messages[main_chat][0]["content"] == "halo, apa kabar?"
    gen_calls = [c for c in bridge.calls if c[0] == "generate_balasan"]
    assert gen_calls and "MODE CHAT HP/SMS" in gen_calls[-1][2]
    assert "WORLD STATE & RPG" in gen_calls[-1][2]


async def test_text_tanpa_pesan_memberi_contoh(tmp_path):
    bot, bridge = _make_bot(tmp_path)
    message = FakeMessage()
    await handle_text_command(bot, message, "<@123>", "Ayu", "")
    assert "contoh" in message.replies[0][0]
    assert bridge.chats == {}


async def test_tod_target_dan_mode_terarah(tmp_path):
    bot, bridge = _make_bot(tmp_path)
    bridge.generate_queue = ["Baik, aku tantang kamu menari."]
    message = FakeMessage()

    await handle_tod_command(bot, message, "<@123> dare", "Ayu", "")

    assert message.replies
    assert "Baik, aku tantang" in message.replies[-1][0]
    gen_calls = [c for c in bridge.calls if c[0] == "generate_balasan"]
    assert gen_calls and "WORLD STATE & RPG" in gen_calls[-1][2]
    user_msgs = [c for c in bridge.calls if c[0] == "kirim_pesan"]
    assert any("MINIGAME TRUTH OR DARE" in c[2] for c in user_msgs)
    assert any("Dare" in c[2] for c in user_msgs)

    bad = FakeMessage()
    await handle_tod_command(bot, bad, "<@123> entah", "Ayu", "")
    assert "truth" in bad.replies[0][0] and "dare" in bad.replies[0][0]


async def test_sleep_karakter_meringkas_memori_lalu_pulih_ke_pagi(tmp_path):
    bot, bridge = _make_bot(tmp_path)
    bridge.generate_queue = ["Selamat malam, mimpi indah ya."]
    session = bot.session
    await session.ensure_ready("Ayu", "")
    main_chat = session.chat_id
    session.state.update(
        {
            "energy": 17,
            "mood": "Ngantuk",
            "world_state": {"location": "Kamar", "time_of_day": "malam", "atmosphere": "gelap"},
        }
    )
    session._save()
    message = FakeMessage()

    await handle_sleep_command(bot, message, "<@123>", "Ayu", "")

    assert "Selamat malam" in message.replies[-1][0]
    assert ("ringkas_memori", main_chat) in bridge.calls
    assert session.energy == 100
    assert session.mood == "Netral"
    assert session.world_state["location"] == "Kamar"
    assert session.world_state["time_of_day"] == "pagi"
    assert session.world_state["atmosphere"] == "pagi hari yang tenang"
    user_msgs = [c for c in bridge.calls if c[0] == "kirim_pesan"]
    assert any("ISTIRAHAT MALAM" in c[2] for c in user_msgs)
    call_names = [c[0] for c in bridge.calls]
    assert call_names.index("ringkas_memori") < call_names.index("generate_balasan")


def test_apply_sleep_effects_dan_override_restore():
    state = default_gameplay_state()
    state.update(
        {
            "energy": 5,
            "mood": "Sedih",
            "world_state": {
                "location": "Kamar",
                "time_of_day": "malam",
                "atmosphere": "sepi",
            },
        }
    )
    result = apply_sleep_effects(state, restore=10)
    assert result["energy"] == 10
    assert result["mood"] == "Ngantuk"
    assert result["world_state"]["time_of_day"] == "pagi"
    assert result["world_state"]["location"] == "Kamar"


async def test_profile_menerima_target_mention(tmp_path):
    bot, bridge = _make_bot(tmp_path)
    bot.png_path = str(tmp_path / "seika.png")
    (tmp_path / "seika.png").write_bytes(b"fake-png")
    message = FakeMessage()

    await handle_profile(bot, message, "Ayu", "<@123>")

    content, kwargs = message.replies[-1]
    assert content is None
    assert kwargs["embed"].title == "Seika"


def test_router_dan_help_memuat_command_fase2():
    for cmd in ("!mind", "!peek", "!text", "!tod", "!sleep"):
        assert cmd in ALL_COMMANDS

    embed = build_help_embed()
    names = [field.name for field in embed.fields]
    assert any("Minigame" in name for name in names)
    text = "\n".join(field.value for field in embed.fields)
    for token in ("!mind", "!peek", "!text", "!tod", "!sleep", "!profile"):
        assert token in text
    assert "!vn" not in text


def test_phone_embed_default_dan_warna():
    embed = build_phone_embed(
        "Seika", "Ayu", "Halo", "Hai!", color=0x123456
    )
    assert embed.color.value == 0x123456
    assert embed.title == "📱 Seika"
    assert "Halo" in embed.description and "Hai!" in embed.description
