import os

from core.cache import FileCache
import core.prompts as prompts
import core.triggers as triggers
from core.triggers import TriggerRegistry


def _bump_mtime(path) -> None:
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns + 1_000_000, stat.st_mtime_ns + 1_000_000))


def test_file_cache_membaca_ulang_setelah_file_berubah(tmp_path):
    path = tmp_path / "data.txt"
    cache = FileCache()
    assert cache.read_text(path) == ""

    path.write_text("satu", encoding="utf-8")
    assert cache.read_text(path) == "satu"

    path.write_text("dua", encoding="utf-8")
    _bump_mtime(path)
    assert cache.read_text(path) == "dua"

    path.unlink()
    assert cache.read_text(path) == ""


def test_load_dan_save_user_persona(tmp_path, monkeypatch):
    persona_path = tmp_path / "UserPersona.txt"
    monkeypatch.setattr(prompts, "_cache", FileCache())
    monkeypatch.setattr(prompts, "BEHAVIOUR_DIR", tmp_path)
    monkeypatch.setattr(prompts, "USER_PERSONA_PATH", persona_path)

    assert prompts.load_user_persona("Default", "desc") == ("Default", "desc")

    persona_path.write_text(
        "# komentar\nName: Ayu\nDescription: Cewek ramah\nbaris dua\n",
        encoding="utf-8",
    )
    assert prompts.load_user_persona("Default", "desc") == (
        "Ayu",
        "Cewek ramah\nbaris dua",
    )

    prompts.save_user_persona("Budi", "Pria biasa")
    assert not (tmp_path / "UserPersona.txt.tmp").exists()
    assert persona_path.read_text(encoding="utf-8") == (
        "Name: Budi\nDescription: Pria biasa\n"
    )
    assert prompts.load_user_persona("Default", "desc") == ("Budi", "Pria biasa")


def test_global_system_prompt_placeholder_dan_cache(tmp_path, monkeypatch):
    prompt_path = tmp_path / "GlobalSystemPrompt.txt"
    monkeypatch.setattr(prompts, "_cache", FileCache())
    monkeypatch.setattr(prompts, "GLOBAL_PROMPT_PATH", prompt_path)

    prompt_path.write_text("Halo {{char}} dan {{User}}", encoding="utf-8")
    assert (
        prompts.load_global_system_prompt("Seika", "Ayu")
        == "Halo Seika dan Ayu"
    )

    prompt_path.write_text("Baru {{char}}", encoding="utf-8")
    _bump_mtime(prompt_path)
    assert prompts.load_global_system_prompt("Seika", "Ayu") == "Baru Seika"


def test_trigger_registry_refresh_dan_word_boundary(tmp_path, monkeypatch):
    trigger_path = tmp_path / "Trigger.txt"
    monkeypatch.setattr(prompts, "_cache", FileCache())
    monkeypatch.setattr(prompts, "TRIGGER_PATH", trigger_path)
    monkeypatch.setattr(triggers, "TRIGGER_PATH", trigger_path)

    trigger_path.write_text("seika = panggil\n", encoding="utf-8")
    registry = TriggerRegistry(["Seika"])
    assert registry.matches("tolong panggil dia")
    assert not registry.matches("dipanggilkan")

    trigger_path.write_text("seika = panggil\nlain = cinta\n", encoding="utf-8")
    _bump_mtime(trigger_path)
    assert registry.matches("ada cinta di sini")
    assert not registry.matches("percintaan")


def test_load_triggers_for_character(tmp_path, monkeypatch):
    trigger_path = tmp_path / "Trigger.txt"
    monkeypatch.setattr(prompts, "_cache", FileCache())
    monkeypatch.setattr(prompts, "TRIGGER_PATH", trigger_path)
    trigger_path.write_text(
        "seika = chan, sei\n* = halo\nother = x\n",
        encoding="utf-8",
    )

    assert prompts.load_triggers_for_character("seika", "Seika") == [
        "chan",
        "sei",
        "halo",
    ]


def test_character_prompt_overlay_additive_override_dan_placeholder(tmp_path, monkeypatch):
    overlay_dir = tmp_path / "CharacterPrompt"
    overlay_dir.mkdir()
    monkeypatch.setattr(prompts, "_cache", FileCache())
    monkeypatch.setattr(prompts, "CHARACTER_PROMPT_DIR", overlay_dir)
    overlay_path = overlay_dir / "seika.txt"

    assert prompts.load_character_prompt("seika", "Seika", "Ayu") == prompts.CharacterPrompt()
    assert prompts.merge_character_prompt("global", prompts.CharacterPrompt()) == "global"

    overlay_path.write_text("Tsundere ke {{user}}, aku {{char}}.", encoding="utf-8")
    overlay = prompts.load_character_prompt("seika", "Seika", "Ayu")
    assert overlay.override is False
    assert overlay.text == "Tsundere ke Ayu, aku Seika."
    merged = prompts.merge_character_prompt("GLOBAL PROMPT", overlay)
    assert merged.startswith("GLOBAL PROMPT")
    assert "Tsundere ke Ayu, aku Seika." in merged

    overlay_path.write_text(
        "\n[OVERRIDE]\nHanya prompt {{char}}.\n", encoding="utf-8"
    )
    _bump_mtime(overlay_path)
    override = prompts.load_character_prompt("seika", "Seika", "Ayu")
    assert override.override is True
    assert override.text == "Hanya prompt Seika."
    assert prompts.merge_character_prompt("GLOBAL PROMPT", override) == "Hanya prompt Seika."


def test_character_prompt_path_aman_dari_traversal(tmp_path, monkeypatch):
    overlay_dir = tmp_path / "CharacterPrompt"
    monkeypatch.setattr(prompts, "CHARACTER_PROMPT_DIR", overlay_dir)

    path = prompts.character_prompt_path("../../rahasia")
    assert path.parent == overlay_dir
    assert path.name == "rahasia.txt"
    assert prompts.character_prompt_path("..").parent == overlay_dir
    assert prompts.character_prompt_path("..").name == "_invalid.txt"
