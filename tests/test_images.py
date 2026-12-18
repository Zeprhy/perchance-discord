from commands.images import _susun_prompt_visual


class FakeBot:
    card = {
        "name": "Seika",
        "description": "Gadis berambut perak dengan seragam sekolah.",
        "personality": "Ramah dan ceria",
        "scenario": "Ruang kelas saat sore",
        "first_mes": "Halo!",
    }


def test_susun_prompt_visual_langsung_tanpa_llm_tambahan():
    prompt = _susun_prompt_visual(
        FakeBot(),
        ["Ayu: Ayo pulang", "Seika: Tunggu sebentar, aku merapikan tas."],
    )

    assert prompt.startswith("Anime illustration of Seika")
    assert "Gadis berambut perak" in prompt
    assert "Ramah dan ceria" in prompt
    assert "Ruang kelas saat sore" in prompt
    assert "Seika: Tunggu sebentar" in prompt
    assert len(prompt) <= 1200


def test_susun_prompt_visual_fallback_first_mes():
    prompt = _susun_prompt_visual(FakeBot(), [])
    assert "Halo!" in prompt
