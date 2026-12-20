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
