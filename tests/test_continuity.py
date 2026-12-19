from core.config import GROUP_PROACTIVE_ENABLED
from core.continuity import check_scene_continuity, continuity_warning
from core.group import RPGroupCoordinator
from core.session import CharacterSession


class _FakeBot:
    def __init__(self, char_id, name):
        self.char_id = char_id
        self.card = {"name": name}
        self.user = None


def _complete_state(**overrides):
    state = {
        "affinity": 10,
        "mood": "Netral",
        "energy": 80,
        "trust": 5,
        "jealousy": 0,
        "outfit": "seragam",
        "mode": "lembut",
        "world_state": {
            "location": "Kafe",
            "time_of_day": "malam",
            "atmosphere": "hangat dan tenang",
        },
    }
    state.update(overrides)
    return state


def test_scene_lengkap_tanpa_peringatan_dan_context_dibangun():
    report = check_scene_continuity(_complete_state(), char_name="Seika")

    assert report.ok is True
    assert report.codes == ()
    assert report.warning_text() == ""
    assert "Lokasi: Kafe" in report.context
    assert "Waktu: malam" in report.context
    assert "Outfit: seragam" in report.context


def test_scene_kosong_melaporkan_field_hilang_sebagai_peringatan():
    report = check_scene_continuity({}, char_name="Seika")

    assert report.ok is False
    for code in (
        "missing_location",
        "missing_time_of_day",
        "missing_atmosphere",
        "missing_outfit",
        "missing_mode",
    ):
        assert code in report.codes
    assert "belum ditentukan" in report.context

    warning = report.warning_text()
    assert warning.startswith("[KONTINUITAS ADEGAN")
    assert "bukan larangan" in warning
    assert "Lokasi adegan belum ditentukan." in warning
    assert warning == continuity_warning({}, char_name="Seika")


def test_scene_waktu_bertentangan_dengan_suasana():
    state = _complete_state(
        world_state={
            "location": "Sekolah",
            "time_of_day": "pagi",
            "atmosphere": "malam sunyi",
        }
    )
    report = check_scene_continuity(state, char_name="Seika")
    assert "time_conflict" in report.codes

    # "sore" dan "malam" juga dianggap bertentangan.
    state["world_state"] = {
        "location": "Sekolah",
        "time_of_day": "sore",
        "atmosphere": "suasana malam",
    }
    assert "time_conflict" in check_scene_continuity(state, char_name="Seika").codes


def test_scene_memeriksa_karakter_terdaftar_di_koordinator_group():
    coordinator = RPGroupCoordinator(enabled=True, proactive_enabled=GROUP_PROACTIVE_ENABLED)
    coordinator.register(_FakeBot("seika", "Seika"))
    coordinator.register(_FakeBot("yume", "Yumenoki"))
    assert coordinator.registered_characters() == {
        "seika": "Seika",
        "yume": "Yumenoki",
    }

    state = _complete_state()
    report = check_scene_continuity(
        state, char_id="seika", char_name="Seika", group=coordinator
    )
    assert report.ok is True

    missing = check_scene_continuity(
        state, char_id="lain", char_name="Lain", group=coordinator
    )
    assert "character_not_registered" in missing.codes

    unknown = check_scene_continuity(
        state, char_name="Rena", known_characters=["Seika", "Yumenoki"]
    )
    assert "character_unknown" in unknown.codes


def test_karakter_tanpa_nama_dilaporkan():
    report = check_scene_continuity(_complete_state(), char_name="")
    assert "missing_character" in report.codes


def test_session_menyuntikkan_peringatan_kontinuitas_ke_extra(tmp_path):
    session = CharacterSession(
        char_id="seika",
        card={"name": "Seika"},
        bridge=object(),
        state_path=tmp_path / "seika_state.json",
    )

    extra_kosong = session.build_extra_instruction("Ayu", "mode khusus")
    assert extra_kosong.startswith("mode khusus")
    assert "[KONTINUITAS ADEGAN" in extra_kosong
    assert "WORLD STATE & RPG" in extra_kosong

    session.set_world_state(
        location="Kafe", time_of_day="malam", atmosphere="hangat tenang"
    )
    session.set_outfit("seragam")
    session.set_mode("lembut")
    assert session.continuity_warning() == ""
    assert "[KONTINUITAS ADEGAN" not in session.build_extra_instruction("Ayu")
