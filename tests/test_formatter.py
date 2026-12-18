from ui.formatter import format_rp_lines, parse_rp_segments


SAMPLE = '*Seika tersenyum.* "Halo, apa kabar?"\n*Dia melambaikan tangan.*'


def test_parse_rp_segments_splits_action_and_dialog():
    segments = parse_rp_segments(SAMPLE)
    assert segments == [
        ("action", "Seika tersenyum."),
        ("dialog", "Halo, apa kabar?"),
        ("action", "Dia melambaikan tangan."),
    ]


def test_format_rp_lines_blockquote():
    lines = format_rp_lines(SAMPLE, "blockquote")
    assert lines == [
        "> *Seika tersenyum.*",
        '**"Halo, apa kabar?"**',
        "> *Dia melambaikan tangan.*",
    ]


def test_format_rp_lines_plain_and_ansi():
    plain = format_rp_lines(SAMPLE, "plain")
    assert plain[0] == "*Seika tersenyum.*"
    assert plain[1] == '**"Halo, apa kabar?"**'

    ansi = format_rp_lines(SAMPLE, "ansi")
    assert ansi[0].startswith("\x1b[")
    assert "Seika tersenyum." in ansi[0]
    assert "Halo, apa kabar?" in ansi[1]


def test_format_rp_lines_empty_falls_back():
    assert format_rp_lines("   ", "blockquote") == [""]
