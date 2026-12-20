from ui.nudge_view import NudgeView


class _FakeStore:
    def __init__(self):
        self.saved = None

    def get(self, channel_id):
        from core.nudge_settings import NudgeSettings

        return NudgeSettings(enabled=True, talkativeness="balanced")

    def set(self, channel_id, settings):
        self.saved = settings


class _FakeInteraction:
    def __init__(self, user_id=1, guild=None):
        self.user = type("U", (), {"id": user_id, "bot": False})()
        self.response = type("R", (), {"defer": lambda *a, **k: None})()
        self.channel = type("C", (), {"id": 12345})()
        self.guild = guild


def test_nudge_view_build_embed_shows_status():
    store = _FakeStore()
    view = NudgeView(store, channel_id=12345, invoker_id=1)
    embed = view.build_embed()
    assert "Enabled" in embed.title or "enabled" in str(embed).lower()


def test_nudge_view_permission_check_blocks_non_admin():
    store = _FakeStore()
    view = NudgeView(store, channel_id=12345, invoker_id=999)
    interaction = _FakeInteraction(user_id=999, guild=type("G", (), {})())
    assert (
        view._has_permission(
            interaction, guild_perms_administrator=False, channel_perms_manage_channels=False
        )
        is False
    )


def test_nudge_view_save_stores_settings():
    store = _FakeStore()
    view = NudgeView(store, channel_id=12345, invoker_id=1)
    settings = view._collect_settings_from_ui()
    view._save_settings(12345, settings)
    assert store.saved is not None
