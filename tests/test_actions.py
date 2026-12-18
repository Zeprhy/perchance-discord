from types import SimpleNamespace

from commands.actions import (
    _bersihkan_target_dari_arg,
    _has_explicit_bot_target,
    _pisahkan_arg_dan_prompt,
    handle_action_command,
)


class FakeMessage:
    def __init__(self, mentions=None, reference=None, content=""):
        self.mentions = list(mentions or [])
        self.reference = reference
        self.content = content
        self.replies = []

    async def reply(self, content=None, **kwargs):
        self.replies.append((content, kwargs))


class FakeBot:
    def __init__(self, triggers=None):
        self.trigger_names = list(triggers or ["Seika"])
        self.card = {"name": "Seika"}
        self.sent = []
        self._any_trigger = False

    def is_any_character_triggered(self, text):
        return self._any_trigger

    async def kirim_dan_balas(
        self, message, prompt_text, user_name, user_persona, format_rp=True
    ):
        self.sent.append((message, prompt_text, user_name, user_persona, format_rp))


def test_pisahkan_arg_dan_prompt():
    assert _pisahkan_arg_dan_prompt("cookies prompt: sambil tersipu") == (
        "cookies",
        "sambil tersipu",
    )
    assert _pisahkan_arg_dan_prompt("cookies") == ("cookies", "")
    assert _pisahkan_arg_dan_prompt("") == ("", "")


def test_bersihkan_target_membuang_mention_dan_nama_trigger():
    bot = FakeBot(triggers=["Seika", "Yumenoki"])
    assert _bersihkan_target_dari_arg(bot, "<@123> cookies") == "cookies"
    assert _bersihkan_target_dari_arg(bot, "Seika cookies") == "cookies"
    assert _bersihkan_target_dari_arg(bot, "Yumenoki cookies") == "cookies"


def test_has_explicit_bot_target_dari_mention():
    message = FakeMessage(mentions=[SimpleNamespace(bot=True, id=1)])
    assert _has_explicit_bot_target(message)
    assert not _has_explicit_bot_target(FakeMessage())


async def test_aksi_mention_ganda_hanya_dijalankan_responder():
    bot = FakeBot()
    message = FakeMessage(mentions=[SimpleNamespace(bot=True, id=1)])

    handled_non = await handle_action_command(
        bot, message, "!hug", "", "Ayu", "", is_targeted=True, is_responder=False
    )
    assert handled_non is True
    assert bot.sent == []

    handled = await handle_action_command(
        bot, message, "!hug", "", "Ayu", "", is_targeted=True, is_responder=True
    )
    assert handled is True
    assert len(bot.sent) == 1
    prompt = bot.sent[0][1]
    assert "Ayu memeluk Seika" in prompt
    assert bot.sent[0][4] is True


async def test_give_membuang_mention_target_dan_menyisipkan_hadiah():
    bot = FakeBot()
    message = FakeMessage(mentions=[SimpleNamespace(bot=True, id=123)])

    await handle_action_command(
        bot,
        message,
        "!give",
        "<@123> cookies prompt: sambil tersipu",
        "Ayu",
        "",
        is_targeted=True,
        is_responder=True,
    )

    assert len(bot.sent) == 1
    prompt = bot.sent[0][1]
    assert "cookies" in prompt
    assert "sambil tersipu" in prompt
    assert "<@123>" not in prompt


async def test_give_tanpa_hadiah_memberi_contoh():
    bot = FakeBot()
    message = FakeMessage(mentions=[SimpleNamespace(bot=True, id=123)])

    await handle_action_command(
        bot,
        message,
        "!give",
        "",
        "Ayu",
        "",
        is_targeted=True,
        is_responder=True,
    )

    assert len(message.replies) == 1
    assert "Sebutkan hadiahnya" in message.replies[0][0]
    assert bot.sent == []


async def test_aksi_tanpa_target_hanya_hint_untuk_responder():
    bot = FakeBot()

    msg_non = FakeMessage()
    await handle_action_command(
        bot, msg_non, "!hug", "", "Ayu", "", is_targeted=False, is_responder=False
    )
    assert msg_non.replies == []

    msg_primary = FakeMessage()
    await handle_action_command(
        bot, msg_primary, "!hug", "", "Ayu", "", is_targeted=False, is_responder=True
    )
    assert len(msg_primary.replies) == 1
    assert "Arahkan aksi" in msg_primary.replies[0][0]


async def test_alias_aksi_dinormalisasi():
    bot = FakeBot()
    message = FakeMessage()
    await handle_action_command(
        bot, message, "!peluk", "", "Ayu", "", is_targeted=True, is_responder=True
    )
    assert len(bot.sent) == 1
    assert "memeluk Seika" in bot.sent[0][1]
