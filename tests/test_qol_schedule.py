from types import SimpleNamespace

from commands.qol import handle_schedule_command
from core.schedule import list_events


class _Session:
    def __init__(self):
        self.state = {
            "world_state": {"location": "", "time_of_day": "", "atmosphere": ""},
            "schedule": [],
        }

    def set_world_state(self, **fields):
        self.state["world_state"].update(
            {k: v for k, v in fields.items() if v is not None}
        )
        return self.state["world_state"]


class _Msg:
    def __init__(self):
        self.replies = []

    async def reply(self, content=None, **kwargs):
        self.replies.append((content, kwargs))
        return SimpleNamespace(id=1)


async def test_schedule_add_list_apply():
    session = _Session()
    msg = _Msg()
    bot = SimpleNamespace(card={"name": "Seika"}, session=session, trigger_names=["Seika"])
    await handle_schedule_command(
        bot, msg, "add Festival Sekolah | sore | halaman sekolah", "Ayu", ""
    )
    events = list_events(session.state)
    assert events and events[0].title == "Festival Sekolah"
    await handle_schedule_command(bot, msg, "list", "Ayu", "")
    assert "Festival Sekolah" in msg.replies[-1][0]
    await handle_schedule_command(bot, msg, "apply 1", "Ayu", "")
    assert session.state["world_state"]["location"] == "halaman sekolah"
    assert session.state["world_state"]["time_of_day"] == "sore"
