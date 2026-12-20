import tempfile
from pathlib import Path

from core.nudge_settings import NudgeSettingsStore
from core.group import RPGroupCoordinator


def test_app_creates_shared_nudge_store():
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "nudge_settings.json"
        store = NudgeSettingsStore(state_path=path)
        assert store is not None


def test_app_wires_nudge_store_to_coordinator():
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "nudge_settings.json"
        store = NudgeSettingsStore(state_path=path)
        group = RPGroupCoordinator(enabled=True, nudge_store=store)
        assert group.nudge_store is store


def test_app_apply_nudge_settings_on_coordinator():
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "nudge_settings.json"
        store = NudgeSettingsStore(state_path=path)
        group = RPGroupCoordinator(enabled=True, nudge_store=store)
        group.apply_nudge_settings(12345, global_proactive_enabled=True)
        # Default dari .env: GROUP_PROACTIVE_ENABLED=true
        assert group.proactive_enabled is True
