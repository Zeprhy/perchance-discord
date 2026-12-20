from types import SimpleNamespace

from commands.qol import handle_event_command
from commands.roleplay import handle_roleplay_command
from commands.router import ALL_COMMANDS
from core.group import RPGroupCoordinator
from core.scene import SceneCoordinator


class _Session:
    def __init__(self):
        self.state = {"world_state": {"location": "", "time_of_day": "", "atmosphere": ""}}

    def set_world_state(self, **fields):
        self.state["world_state"].update(
            {k: v for k, v in fields.items() if v is not None}
        )
        return self.state["world_state"]


class _Msg:
    def __init__(self):
        self.replies = []
        self.channel = SimpleNamespace(id=555)

    async def reply(self, content=None, **kwargs):
        self.replies.append(content)
        return SimpleNamespace(id=1)


class _Bot:
    def __init__(self):
        self.card = {"name": "Seika"}
        self.session = _Session()
        self.group = RPGroupCoordinator(enabled=True, scene=SceneCoordinator())
        self.calls = []

    async def kirim_dan_balas(self, message, prompt, user_name, user_persona, **kwargs):
        self.calls.append(prompt)
        return "ok"


async def test_scene_command_menampilkan_dan_mengatur_scene():
    bot = _Bot()
    msg = _Msg()
    await handle_roleplay_command(
        bot, msg, "!scene", "Kafe | malam | hujan", "Ayu", ""
    )
    scene = bot.group.scene.get(555)
    assert scene.location == "Kafe"
    assert scene.time_of_day == "malam"
    assert scene.atmosphere == "hujan"
    assert bot.session.state["world_state"]["location"] == "Kafe"
    assert bot.calls and "SCENE CHANGE" in bot.calls[-1]
    calls_before = len(bot.calls)
    await handle_roleplay_command(bot, msg, "!scene", "", "Ayu", "")
    assert "Kafe" in msg.replies[-1]
    assert len(bot.calls) == calls_before


async def test_event_command_manual_random_dan_tampil():
    bot = _Bot()
    msg = _Msg()
    await handle_event_command(bot, msg, "Lampu mati", "Ayu", "")
    scene = bot.group.scene.get(555)
    assert scene.events[-1].description == "Lampu mati"
    assert bot.calls and "EVENT ADEGAN" in bot.calls[-1]
    await handle_event_command(bot, msg, "random", "Ayu", "")
    assert len(scene.events) == 2
    await handle_event_command(bot, msg, "", "Ayu", "")
    assert "Lampu mati" in msg.replies[-1]
    await handle_event_command(bot, msg, "   ", "Ayu", "")
    assert len(bot.group.scene.get(555).events) == 2


def test_router_memuat_event_command():
    assert "!event" in ALL_COMMANDS
