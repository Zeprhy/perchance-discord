import asyncio
from types import SimpleNamespace

from commands.replies import handle_continue, handle_edit, handle_regenerate


class FakeTarget:
    def __init__(self):
        self.edits = []

    async def edit(self, **kwargs):
        self.edits.append(kwargs)
        self.content = kwargs.get("content")


class FakeMessage:
    def __init__(self, channel):
        self.channel = channel
        self.replies = []

    async def reply(self, content=None, **kwargs):
        self.replies.append((content, kwargs))
        return content


class FakeChannel:
    def __init__(self):
        self.id = 42


class FakeSession:
    def __init__(self):
        self.regenerate_result = "Halo baru dari regenerate"
        self.continue_result = ("Awal", "Awal lanjutan")
        self.edit_result = True
        self.calls = []

    async def regenerate_last(self, user_name, user_persona):
        self.calls.append(("regenerate", user_name, user_persona))
        return self.regenerate_result

    async def continue_last(self, user_name, user_persona, instruction=""):
        self.calls.append(("continue", user_name, user_persona, instruction))
        return self.continue_result

    async def edit_last(self, user_name, user_persona, new_text):
        self.calls.append(("edit", user_name, user_persona, new_text))
        return self.edit_result


class FakeBot:
    def __init__(self):
        self.turn_lock = asyncio.Lock()
        self.session = FakeSession()
        self.user = SimpleNamespace(id=999)
        self._last_reply_messages = {}


def _setup():
    bot = FakeBot()
    channel = FakeChannel()
    target = FakeTarget()
    bot._last_reply_messages[channel.id] = target
    message = FakeMessage(channel)
    return bot, message, target


async def test_handle_regenerate_mengedit_pesan_balasan_terakhir():
    bot, message, target = _setup()

    await handle_regenerate(bot, message, "Ayu", "cewek")

    assert bot.session.calls == [("regenerate", "Ayu", "cewek")]
    assert len(target.edits) == 1
    assert "Halo baru dari regenerate" in target.edits[0]["content"]
    assert message.replies == []


async def test_handle_regenerate_tanpa_balasan_memberi_info():
    bot, message, target = _setup()
    bot.session.regenerate_result = None

    await handle_regenerate(bot, message, "Ayu", "cewek")

    assert target.edits == []
    assert len(message.replies) == 1
    assert "Belum ada balasan" in message.replies[0][0]


async def test_handle_continue_mengedit_dengan_teks_gabungan():
    bot, message, target = _setup()

    await handle_continue(bot, message, "lebih dramatis", "Ayu", "cewek")

    assert bot.session.calls == [("continue", "Ayu", "cewek", "lebih dramatis")]
    assert len(target.edits) == 1
    assert "Awal" in target.edits[0]["content"]
    assert "lanjutan" in target.edits[0]["content"]


async def test_handle_continue_tanpa_lanjutan_memberi_info():
    bot, message, target = _setup()
    bot.session.continue_result = ("Awal", "Awal")

    await handle_continue(bot, message, "", "Ayu", "cewek")

    assert target.edits == []
    assert "Tidak ada lanjutan" in message.replies[0][0]


async def test_handle_edit_mengganti_balasan_terakhir():
    bot, message, target = _setup()

    await handle_edit(bot, message, "Teks hasil edit", "Ayu", "cewek")

    assert bot.session.calls == [("edit", "Ayu", "cewek", "Teks hasil edit")]
    assert len(target.edits) == 1
    assert "Teks hasil edit" in target.edits[0]["content"]


async def test_handle_edit_tanpa_argumen_tidak_memanggil_session():
    bot, message, target = _setup()

    await handle_edit(bot, message, "   ", "Ayu", "cewek")

    assert bot.session.calls == []
    assert target.edits == []
    assert "Contoh penggunaan" in message.replies[0][0]


async def test_handle_edit_tanpa_balasan_memberi_info():
    bot, message, target = _setup()
    bot.session.edit_result = False

    await handle_edit(bot, message, "baru", "Ayu", "cewek")

    assert target.edits == []
    assert "Belum ada balasan" in message.replies[0][0]
