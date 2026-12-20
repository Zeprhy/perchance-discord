import random

from core.scene import (
    MAX_SCENE_EVENTS,
    SCENE_EVENT_TEMPLATES,
    SceneEvent,
    SceneState,
    format_scene_context,
    generate_random_event,
    normalize_scene,
    record_event,
)


def test_normalize_scene_mengabaikan_input_rusak():
    scene = normalize_scene(
        {
            "location": "  Kafe  ",
            "active_characters": ["seika", "seika", 3, ""],
            "events": [{"description": "Lampu mati"}, {"description": "  "}, "bukan dict"],
        }
    )
    assert scene.location == "Kafe"
    assert scene.active_characters == ["seika", "3"]
    assert [event.description for event in scene.events] == ["Lampu mati"]
    assert normalize_scene(None).location == ""
    assert normalize_scene("rusak").location == ""


def test_format_scene_context_kosong_dan_berisi():
    assert format_scene_context(SceneState()) == ""
    scene = SceneState(
        location="Kafe",
        time_of_day="malam",
        atmosphere="hujan",
        active_characters=["Seika", "Ren"],
        events=[SceneEvent("Lampu mati")],
    )
    text = format_scene_context(scene)
    assert "[SCENE ADEGAN BERSAMA]" in text
    assert "Lokasi: Kafe" in text
    assert "Waktu: malam" in text
    assert "Suasana: hujan" in text
    assert "Karakter aktif: Seika, Ren" in text
    assert "Lampu mati" in text


def test_record_event_menyimpan_dan_membatasi():
    scene = SceneState()
    for i in range(MAX_SCENE_EVENTS + 2):
        record_event(scene, f"event {i}")
    assert len(scene.events) == MAX_SCENE_EVENTS
    assert scene.events[-1].description == f"event {MAX_SCENE_EVENTS + 1}"
    assert record_event(scene, "   ") is None


def test_generate_random_event_deterministik():
    a = generate_random_event(random.Random(7))
    b = generate_random_event(random.Random(7))
    assert a == b
    assert a.description in SCENE_EVENT_TEMPLATES


from core.scene import SceneCoordinator


def test_scene_coordinator_per_channel_terisolasi():
    coord = SceneCoordinator()
    coord.set_scene(1, location="Kafe", time_of_day="malam", atmosphere="hujan")
    coord.add_active(1, "seika")
    coord.push_event(1, "Lampu mati")
    assert coord.get(1).location == "Kafe"
    assert coord.get("1").location == "Kafe"
    assert coord.get(2).location == ""
    assert coord.get(1).active_characters == ["seika"]
    assert "Lampu mati" in coord.context(1)
    assert coord.context(2) == ""


def test_scene_coordinator_persist_dan_reload(tmp_path):
    path = tmp_path / "scenes.json"
    coord = SceneCoordinator(path)
    coord.set_scene("555", location="Kafe")
    coord.push_event("555", "Hujan turun")
    reloaded = SceneCoordinator(path)
    assert reloaded.get("555").location == "Kafe"
    assert reloaded.get("555").events[-1].description == "Hujan turun"


def test_maybe_random_event_mengikuti_chance_dan_enabled():
    coord = SceneCoordinator()
    assert coord.maybe_random_event(1, chance=0.0) is None
    assert coord.maybe_random_event(1, chance=1.0, enabled=False) is None
    event = coord.maybe_random_event(1, chance=1.0, rng=random.Random(1))
    assert event is not None
    assert coord.get(1).events[-1].description == event.description
