# tests/test_golden.py
from pathlib import Path

from tools.golden import live_enabled, run_case

GOLDEN = Path("tests/golden/basic")


def test_golden_basic_lulus():
    ok, diff = run_case(GOLDEN / "case.json", GOLDEN / "expected.txt")
    assert ok, diff


def test_golden_mendeteksi_perubahan_satu_kata(tmp_path):
    expected = tmp_path / "expected.txt"
    text = (GOLDEN / "expected.txt").read_text(encoding="utf-8")
    expected.write_text(text.replace("Kafe", "Pantai", 1), encoding="utf-8")
    ok, diff = run_case(GOLDEN / "case.json", expected)
    assert not ok and "Pantai" in diff


def test_golden_live_skip_tanpa_env(monkeypatch):
    monkeypatch.delenv("RUN_LIVE_GOLDEN", raising=False)
    assert live_enabled() is False
