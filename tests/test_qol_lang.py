from types import SimpleNamespace

import core.runtime_settings as rs
from commands.qol import handle_lang_command


class _Msg:
    def __init__(self):
        self.replies = []

    async def reply(self, content=None, **kwargs):
        self.replies.append((content, kwargs))
        return SimpleNamespace(id=1)


def test_normalize_language():
    assert rs.normalize_language("EN") == "en"
    assert rs.normalize_language("jp") == "jp"
    assert rs.normalize_language("xx") == "id"


async def test_lang_command_mengubah_setting(tmp_path, monkeypatch):
    monkeypatch.setattr(rs, "SETTINGS_PATH", tmp_path / "runtime_settings.json")
    msg = _Msg()
    bot = SimpleNamespace(card={"name": "Seika"}, session=object(), trigger_names=["Seika"])
    await handle_lang_command(bot, msg, "en", "Ayu", "")
    assert rs.get_language() == "en"
    assert "English" in rs.language_instruction()
    await handle_lang_command(bot, msg, "id", "Ayu", "")
    assert rs.get_language() == "id"
