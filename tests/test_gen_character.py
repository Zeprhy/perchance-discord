import pytest

from tools.gen_character import generate_character, sanitize_name


def test_generate_character_membuat_overlay_dan_trigger(tmp_path):
    result = generate_character("Rena Oomiya", "tsundere", base_dir=tmp_path)
    overlay = tmp_path / "behaviour" / "CharacterPrompt" / "Rena Oomiya.txt"
    trigger = tmp_path / "behaviour" / "Trigger.txt"
    assert overlay.exists()
    content = overlay.read_text(encoding="utf-8")
    assert "{{char}}" in content and "tsundere" in content.lower()
    assert "Rena Oomiya =" in trigger.read_text(encoding="utf-8")
    assert result["overlay_status"] == "created"


def test_generate_character_idempoten_tanpa_force(tmp_path):
    generate_character("Rena Oomiya", "tsundere", base_dir=tmp_path)
    overlay = tmp_path / "behaviour" / "CharacterPrompt" / "Rena Oomiya.txt"
    overlay.write_text("isi lama", encoding="utf-8")
    result = generate_character("Rena Oomiya", "tsundere", base_dir=tmp_path)
    assert overlay.read_text(encoding="utf-8") == "isi lama"
    assert result["overlay_status"] == "skipped"
    generate_character("Rena Oomiya", "tsundere", base_dir=tmp_path, force=True)
    assert overlay.read_text(encoding="utf-8") != "isi lama"


def test_sanitize_name_dan_archetype_invalid(tmp_path):
    assert sanitize_name("../../Rena: Oomiya?") == "Rena Oomiya"
    with pytest.raises(ValueError):
        generate_character("Rena", "tidak_ada", base_dir=tmp_path)
