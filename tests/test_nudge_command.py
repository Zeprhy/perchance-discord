from commands.nudge import handle_nudge_command


class _FakeBot:
    def __init__(self):
        self.card = {"name": "Seika"}
        self.session = type("S", (), {"set_world_state": lambda **k: None})()


class _FakeMessage:
    def __init__(self):
        self.channel = type("C", (), {"id": 12345})()
        self.replies = []

    async def reply(self, content=None, **kwargs):
        self.replies.append(content)


async def test_nudge_command_opens_view():
    bot = _FakeBot()
    msg = _FakeMessage()
    await handle_nudge_command(bot, msg, "!nudge", "", "Ayu", "")
    assert len(msg.replies) == 1
    assert "Nudge" in msg.replies[0] or "nudge" in msg.replies[0].lower()


def test_router_has_nudge_command():
    from commands.router import ALL_COMMANDS

    assert "!nudge" in ALL_COMMANDS
