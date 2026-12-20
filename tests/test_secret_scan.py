from pathlib import Path

from tools import scan_secrets

FAKE_DISCORD = "M" + "a" * 23 + "." + "b" * 6 + "." + "c" * 27


def test_scan_text_detects_discord_token():
    findings = scan_secrets.scan_text(f"token={FAKE_DISCORD}\n")
    assert any(rule == "discord_token" for _, rule in findings)


def test_env_example_has_no_secret_findings():
    text = Path(".env.example").read_text(encoding="utf-8")
    assert scan_secrets.scan_text(text) == []


def test_scan_paths_and_main_exit_codes(tmp_path):
    bad = tmp_path / "bad.txt"
    bad.write_text(f"discord={FAKE_DISCORD}\n", encoding="utf-8")
    clean = tmp_path / "clean.txt"
    clean.write_text("halo dunia\n", encoding="utf-8")
    assert scan_secrets.main([str(clean)]) == 0
    assert scan_secrets.main([str(bad)]) == 1
    findings = scan_secrets.scan_paths([bad])
    assert findings and findings[0]["rule"] == "discord_token"


def test_scan_directory_tidak_melewati_file_env(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(f"DISCORD_TOKEN={FAKE_DISCORD}\n", encoding="utf-8")
    findings = scan_secrets.scan_paths([tmp_path])
    assert any(finding["rule"] == "discord_token" for finding in findings)
    assert scan_secrets.main([str(tmp_path)]) == 1
