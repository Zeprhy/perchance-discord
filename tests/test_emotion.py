from core.emotion import EmotionEvent, apply_event, is_proactive_ready
from core.rpg_state import default_gameplay_state


def test_transisi_aksi_dan_prioritas_energi():
    state = default_gameplay_state()
    state["energy"] = 50
    gift = apply_event(state, EmotionEvent("action", value="!give"))
    assert gift["mood"] == "Senang" and gift["affinity"] == 5
    state.update(gift)
    state["energy"] = 10
    tired = apply_event(state, EmotionEvent("action", value="!kiss"))
    assert tired["mood"] == "Ngantuk"


def test_decay_cemburu_saat_tanpa_mention():
    state = default_gameplay_state()
    state["jealousy"] = 20
    result = apply_event(state, EmotionEvent("turn", decay=2))
    assert result["jealousy"] == 18
    mention = apply_event(state, EmotionEvent("turn", other_names=("Yumenoki",), decay=2))
    assert mention["jealousy"] == 35 and mention["mood"] == "Kesal"


def test_nilai_di_luar_rentang_di_clamp():
    state = default_gameplay_state()
    state["energy"] = 99
    result = apply_event(state, EmotionEvent("action", value="!massage"))
    assert 0 <= result["energy"] <= 100


def test_is_proactive_ready():
    state = default_gameplay_state()
    assert is_proactive_ready(state, threshold=0) is True
    state["energy"] = 0
    assert is_proactive_ready(state, threshold=0) is False
