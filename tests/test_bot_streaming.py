import asyncio

import core.bot as bot_module
from core.bot import CharacterBot


class FakeTyping:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class FakeSentMessage:
    def __init__(self, content=None, mention_author=None):
        self.content = content
        self.mention_author = mention_author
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
        self.sent_replies = []

    def typing(self):
        return FakeTyping()

    async def history(self, limit=20):
        if False:
            yield None


class FakeMessage:
    def __init__(self):
        self.id = 888
        self.channel = FakeChannel()
        self.replies = []

    async def reply(self, content=None, **kwargs):
        sent = FakeSentMessage(content=content, mention_author=kwargs.get("mention_author"))
        self.replies.append(sent)
        self.channel.sent_replies.append(sent)
        return sent


class FakeSession:
    async def ensure_ready(self, user_name, user_persona):
        return "chat_1"


class StreamingBridge:
    def __init__(self):
        self.extra_instructions = []
        self.sent_messages = []

    async def kirim_pesan(self, chat_id, user_name, prompt_text):
        self.sent_messages.append((chat_id, user_name, prompt_text))

    async def generate_balasan_stream(
        self, chat_id, char_name, extra_instruction="", on_token=None
    ):
        self.extra_instructions.append(extra_instruction)
        await on_token("[[Seika]]: ")
        await on_token("Halo")
        await on_token(" dunia")
        return "Halo dunia"


class FakeGroup:
    async def collect_context(self, bot, channel, exclude_message_id=None):
        return "KONTEKS GRUP"

    def maybe_schedule_reactions(self, *args, **kwargs):
        return []


def _bot(bridge, group=None):
    bot = object.__new__(CharacterBot)
    bot.card = {"name": "Seika"}
    bot.bridge = bridge
    bot.session = FakeSession()
    bot.group = group
    bot.turn_lock = asyncio.Lock()
    bot._last_reply_messages = {}
    return bot


async def test_kirim_dan_balas_streaming_preview_lalu_kirim_hasil_terformat():
    bridge = StreamingBridge()
    bot = _bot(bridge)
    message = FakeMessage()

    result = await CharacterBot.kirim_dan_balas(
        bot, message, "Halo Seika", "Ayu", "cewek"
    )

    assert result == "Halo dunia"
    # Reply pertama = preview streaming (mention_author=False), lalu dihapus.
    assert len(message.replies) >= 2
    preview = message.replies[0]
    assert preview.mention_author is False
    assert preview.deleted is True
    final = message.replies[-1]
    assert "Halo dunia" in final.content
    assert bot._last_reply_messages[message.channel.id] is final


async def test_kirim_dan_balas_mengirim_konteks_grup_ke_generate(monkeypatch):
    monkeypatch.setattr(
        bot_module, "dialogue_length_instruction", lambda: "PANJANG DIALOG"
    )
    bridge = StreamingBridge()
    bot = _bot(bridge, group=FakeGroup())
    message = FakeMessage()

    await CharacterBot.kirim_dan_balas(
        bot, message, "Halo Seika", "Ayu", "cewek"
    )

    assert bridge.extra_instructions == ["KONTEKS GRUP\n\nPANJANG DIALOG"]


async def test_kirim_dan_balas_tanpa_format_rp_tidak_mengirim_instruksi_panjang(
    monkeypatch,
):
    monkeypatch.setattr(
        bot_module, "dialogue_length_instruction", lambda: "PANJANG DIALOG"
    )
    bridge = StreamingBridge()
    bot = _bot(bridge)
    message = FakeMessage()

    await CharacterBot.kirim_dan_balas(
        bot, message, "Halo Seika", "Ayu", "cewek", format_rp=False
    )

    assert bridge.extra_instructions == [""]
