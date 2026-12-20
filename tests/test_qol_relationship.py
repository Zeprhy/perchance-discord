from types import SimpleNamespace

from commands.qol import handle_relationship_command
from core.rpg_state import clamp_affinity, default_gameplay_state


class _Session:
    def __init__(self):
        self.state = default_gameplay_state()

    @property
    def affinity(self):
        return self.state["affinity"]

    def adjust_affinity(self, delta):
        self.state["affinity"] = clamp_affinity(self.state["affinity"] + delta)
        return self.state["affinity"]


class _Msg:
    def __init__(self):
        self.replies = []

    async def reply(self, content=None, **kwargs):
        self.replies.append((content, kwargs))
        return SimpleNamespace(id=1)


async def test_relationship_lihat_dan_ubah_affinity():
    bot = SimpleNamespace(card={"name": "Seika"}, session=_Session(), trigger_names=["Seika"])
    msg = _Msg()
    await handle_relationship_command(bot, msg, "", "Ayu", "")
    assert "affinity" in msg.replies[-1][0].lower()
    await handle_relationship_command(bot, msg, "+10", "Ayu", "")
    assert bot.session.state["affinity"] == 10
    assert "10" in msg.replies[-1][0]


async def test_relationship_membuka_scene_khusus_saat_dekat():
    bot = SimpleNamespace(card={"name": "Seika"}, session=_Session(), trigger_names=["Seika"])
    bot.session.state["affinity"] = 55
    msg = _Msg()
    await handle_relationship_command(bot, msg, "+10", "Ayu", "")
    assert bot.session.state["affinity"] == 65
    assert "Dekat" in msg.replies[-1][0]
    assert "Scene khusus" in msg.replies[-1][0]
