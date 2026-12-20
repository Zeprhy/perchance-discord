import asyncio
from types import SimpleNamespace

import core.bot as bot_module
from core.bot import CharacterBot
from core.group import RPGroupCoordinator
from core.scene import SceneCoordinator


class _Typing:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class _Sent:
    def __init__(self, content=None, **kwargs):
        self.content = content
        self.kwargs = kwargs
        self.deleted = False

    async def edit(self, content=None, **kwargs):
        self.content = content

    async def delete(self):
        self.deleted = True


class _Channel:
    def __init__(self):
        self.id = 777

    def typing(self):
        return _Typing()


class _Message:
    def __init__(self):
        self.id = 888
        self.channel = _Channel()
        self.replies = []

    async def reply(self, content=None, **kwargs):
        sent = _Sent(content, **kwargs)
        self.replies.append(sent)
        return sent


class _Session:
    async def ensure_ready(self, user_name, user_persona):
        return "chat_1"


class _Bridge:
    def __init__(self):
        self.extra_instructions = []

    async def kirim_pesan(self, chat_id, user_name, prompt_text):
        return None

    async def generate_balasan_stream(
        self, chat_id, char_name, extra_instruction="", on_token=None
    ):
        self.extra_instructions.append(extra_instruction)
        return "Halo"

    async def generate_balasan(self, chat_id, char_name, extra_instruction=""):
        self.extra_instructions.append(extra_instruction)
        return "Halo"


class _Group:
    def __init__(self, scene_text="SCENE KONTEKS"):
        self.scene_text = scene_text

    async def collect_context(self, bot, channel, exclude_message_id=None):
        return ""

    def scene_context(self, channel):
        return self.scene_text

    def maybe_schedule_reactions(self, *args, **kwargs):
        return []


def _bot(bridge, group=None):
    bot = object.__new__(CharacterBot)
    bot.char_id = "seika"
    bot.card = {"name": "Seika"}
    bot.bridge = bridge
    bot.session = _Session()
    bot.group = group
    bot.turn_lock = asyncio.Lock()
    bot._last_reply_messages = {}
    bot._active_views = {}
    return bot


async def test_kirim_dan_balas_menyertakan_scene_context(monkeypatch):
    monkeypatch.setattr(bot_module, "dialogue_length_instruction", lambda: "")
    bridge = _Bridge()
    bot = _bot(bridge, group=_Group())
    await CharacterBot.kirim_dan_balas(bot, _Message(), "Halo", "Ayu", "")
    assert "SCENE KONTEKS" in bridge.extra_instructions[-1]


async def test_kirim_dan_balas_aman_tanpa_scene_context_di_group_lama(monkeypatch):
    monkeypatch.setattr(bot_module, "dialogue_length_instruction", lambda: "")

    class _OldGroup:
        async def collect_context(self, bot, channel, exclude_message_id=None):
            return ""

        def maybe_schedule_reactions(self, *args, **kwargs):
            return []

    bridge = _Bridge()
    bot = _bot(bridge, group=_OldGroup())
    await CharacterBot.kirim_dan_balas(bot, _Message(), "Halo", "Ayu", "")
    assert bridge.extra_instructions[-1] == ""


def test_group_scene_methods_dan_note_active_character():
    coordinator = RPGroupCoordinator(enabled=True, scene=SceneCoordinator())
    channel = SimpleNamespace(id=321)
    coordinator.note_active_character(channel, "seika")
    coordinator.set_scene(channel, location="Kafe", time_of_day="malam", atmosphere="hujan")
    coordinator.push_scene_event(channel, "Lampu mati")
    assert coordinator.scene.get(321).location == "Kafe"
    assert coordinator.scene.get(321).active_characters == ["seika"]
    context = coordinator.scene_context(channel)
    assert "Kafe" in context and "Lampu mati" in context
