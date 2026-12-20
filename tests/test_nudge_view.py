from unittest.mock import PropertyMock, patch

from ui.nudge_view import NudgeView, NudgeAdvancedModal


class _FakeStore:
    def __init__(self):
        self.saved = None
        self._overrides = {}

    def get(self, channel_id):
        from core.nudge_settings import NudgeSettings

        key = str(channel_id)
        if key in self._overrides:
            return self._overrides[key]
        return NudgeSettings(enabled=True, talkativeness="balanced")

    def set(self, channel_id, settings):
        self.saved = settings
        self._overrides[str(channel_id)] = settings

    def reset(self, channel_id):
        self._overrides.pop(str(channel_id), None)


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


class _FakeSelectInteraction:
    def __init__(self, values, user_id=1, guild=None):
        self.user = type("U", (), {"id": user_id, "bot": False})()
        self.response = _FakeResponse()
        self.channel = type("C", (), {"id": 12345})()
        self.guild = guild
        self.data = {"values": values}
        self.followup = _FakeFollowup()


class _FakeModalInteraction:
    def __init__(self, user_id=1):
        self.user = type("U", (), {"id": user_id, "bot": False})()
        self.response = _FakeResponse()
        self.channel = type("C", (), {"id": 12345})()
        self.guild = None
        self.followup = _FakeFollowup()


async def _noop(*a, **k):
    pass


class _FakeResponse:
    def __init__(self):
        self.defer = _noop
        self.edit_message = _noop
        self.send_message = _noop


class _FakeFollowup:
    def __init__(self):
        self.send = _noop


async def test_select_menu_talkativeness_changes_setting():
    store = _FakeStore()
    view = NudgeView(store, channel_id=12345, invoker_id=1)
    interaction = _FakeSelectInteraction(values=["talkativeness"], user_id=1)
    await view._on_select(interaction)
    got = store.get(12345)
    assert got.talkativeness != "balanced"  # berubah dari default


async def test_modal_validates_negative_idle():
    store = _FakeStore()
    view = NudgeView(store, channel_id=12345, invoker_id=1)
    modal = NudgeAdvancedModal(view)
    interaction = _FakeModalInteraction(user_id=1)
    with patch.object(
        type(modal.idle_seconds), "value", PropertyMock(return_value="-5")
    ), patch.object(
        type(modal.cooldown), "value", PropertyMock(return_value="300")
    ), patch.object(
        type(modal.max_per_hour), "value", PropertyMock(return_value="3")
    ), patch.object(
        type(modal.min_scene_event_interval), "value", PropertyMock(return_value="60")
    ):
        await modal.on_submit(interaction)
    got = store.get(12345)
    assert got.idle_seconds == 180.0  # tidak berubah karena ditolak


async def test_reset_to_default_removes_override():
    store = _FakeStore()
    view = NudgeView(store, channel_id=12345, invoker_id=1)
    # Set override dulu
    from core.nudge_settings import NudgeSettings

    store.set(12345, NudgeSettings(enabled=False, talkativeness="silent"))
    assert store.get(12345).enabled is False
    # Reset via select menu
    interaction = _FakeSelectInteraction(values=["reset"], user_id=1)
    await view._on_select(interaction)
    got = store.get(12345)
    assert got.enabled is True  # kembali ke default (.env)


class _FakePerms:
    def __init__(self, administrator=False, manage_channels=False):
        self.administrator = administrator
        self.manage_channels = manage_channels


class _FakePermChannel:
    def __init__(self, cid=12345, perms=None):
        self.id = cid
        self._perms = perms or _FakePerms()

    def permissions_for(self, user):
        return self._perms


class _FakePermInteraction:
    def __init__(
        self,
        values,
        user_id=1,
        guild_admin=False,
        channel_manage=False,
        dm=False,
    ):
        self.user = type("U", (), {"id": user_id, "bot": False})()
        self.response = _FakeResponse()
        self.channel = _FakePermChannel(12345, _FakePerms(guild_admin, channel_manage))
        self.guild = None if dm else type("G", (), {})()
        self.data = {"values": values}
        self.followup = _FakeFollowup()
        self.guild_permissions = _FakePerms(guild_admin, channel_manage)


async def test_on_select_blocked_when_no_permission(monkeypatch):
    """Non-admin tanpa manage_channels di guild harus diblokir oleh callback."""
    store = _FakeStore()
    view = NudgeView(store, channel_id=12345, invoker_id=1)
    interaction = _FakePermInteraction(
        values=["main_toggle"], user_id=5, guild_admin=False, channel_manage=False
    )
    await view._on_select(interaction)
    # Settings tidak boleh berubah
    assert store.get(12345).enabled is True


async def test_on_select_allowed_when_administrator():
    """Administrator di guild diizinkan mengubah pengaturan."""
    store = _FakeStore()
    view = NudgeView(store, channel_id=12345, invoker_id=5)
    interaction = _FakePermInteraction(
        values=["main_toggle"], user_id=5, guild_admin=True, channel_manage=False
    )
    await view._on_select(interaction)
    assert store.get(12345).enabled is False  # toggled


async def test_on_select_allowed_when_manage_channels():
    """Pengguna dengan manage_channels di guild diizinkan."""
    store = _FakeStore()
    view = NudgeView(store, channel_id=12345, invoker_id=5)
    interaction = _FakePermInteraction(
        values=["main_toggle"], user_id=5, guild_admin=False, channel_manage=True
    )
    await view._on_select(interaction)
    assert store.get(12345).enabled is False  # toggled


async def test_on_select_allowed_in_dm_without_permission():
    """DM diizinkan tanpa check guild permission."""
    store = _FakeStore()
    view = NudgeView(store, channel_id=12345, invoker_id=5)
    interaction = _FakePermInteraction(
        values=["main_toggle"], user_id=5, guild_admin=False, channel_manage=False, dm=True
    )
    await view._on_select(interaction)
    assert store.get(12345).enabled is False  # toggled


async def test_on_toggle_blocked_when_no_permission():
    """Tombol toggle juga harus dihormati permission check."""
    store = _FakeStore()
    view = NudgeView(store, channel_id=12345, invoker_id=5)
    interaction = _FakePermInteraction(
        values=[], user_id=5, guild_admin=False, channel_manage=False
    )
    await view._on_toggle(interaction)
    assert store.get(12345).enabled is True  # tidak berubah


async def test_advanced_modal_sets_custom_talkativeness():
    """Modal advanced dapat mengatur talkativeness custom 0-100."""
    store = _FakeStore()
    view = NudgeView(store, channel_id=12345, invoker_id=1)
    modal = NudgeAdvancedModal(view)
    interaction = _FakeModalInteraction(user_id=1)
    modal.idle_seconds._value = "180"
    modal.cooldown._value = "300"
    modal.max_per_hour._value = "3"
    modal.min_scene_event_interval._value = "60"
    modal.talkativeness_custom._value = "70"
    await modal.on_submit(interaction)
    got = store.get(12345)
    assert got.talkativeness == "custom"
    assert got.talkativeness_value == 70
    assert got.idle_seconds == 180.0


async def test_advanced_modal_rejects_out_of_range_custom_talkativeness():
    """Custom talkativeness di luar 0-100 ditolak."""
    store = _FakeStore()
    view = NudgeView(store, channel_id=12345, invoker_id=1)
    modal = NudgeAdvancedModal(view)
    interaction = _FakeModalInteraction(user_id=1)
    modal.idle_seconds._value = "180"
    modal.cooldown._value = "300"
    modal.max_per_hour._value = "3"
    modal.min_scene_event_interval._value = "60"
    modal.talkativeness_custom._value = "150"
    await modal.on_submit(interaction)
    got = store.get(12345)
    assert got.talkativeness != "custom"  # tidak berubah
