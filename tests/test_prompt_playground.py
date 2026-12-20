from core.cache import FileCache
import core.prompts as prompts
from tools import prompt_playground


def test_build_prompt_bundle_urutan_dan_override(tmp_path, monkeypatch):
    overlay_dir = tmp_path / "CharacterPrompt"
    overlay_dir.mkdir()
    (overlay_dir / "seika.txt").write_text(
        "Sifat {{char}} ke {{user}}.", encoding="utf-8"
    )
    monkeypatch.setattr(prompts, "CHARACTER_PROMPT_DIR", overlay_dir)
    monkeypatch.setattr(prompts, "_cache", FileCache())
    state = {
        "affinity": 30,
        "energy": 80,
        "mood": "Senang",
        "world_state": {"location": "Kafe", "time_of_day": "malam", "atmosphere": "hangat"},
        "outfit": "seragam",
        "mode": "lembut",
    }
    bundle = prompt_playground.build_prompt_bundle(
        char_id="seika",
        char_name="Seika",
        user_name="Ayu",
        user_persona="ramah",
        state=state,
        context_text="konteks tambahan",
        extra_instruction="mode khusus",
    )
    final = bundle["final_instruction"]
    assert final.startswith("mode khusus")
    assert final.index("Sifat Seika ke Ayu.") < final.index("Lokasi: Kafe")
    assert "konteks tambahan" in final
    assert "Seika" in bundle["effective_prompt"]


def test_dry_run_tidak_memanggil_bridge(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(prompt_playground, "CHARACTERS_DIR", tmp_path / "characters")
    monkeypatch.setattr(prompt_playground, "HISTORY_DIR", tmp_path / "history")

    def boom():
        raise AssertionError("bridge tidak boleh dibuat saat dry-run")

    monkeypatch.setattr(prompt_playground, "_create_bridge", boom)
    assert prompt_playground.main(["--char", "Seika", "--dry-run"]) == 0
    assert "Seika" in capsys.readouterr().out
