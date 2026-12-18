from core.routing import choose_responder, parse_command


def test_choose_responder_dm_always_true():
    assert choose_responder(
        is_self_primary=False,
        is_dm=True,
        self_id=2,
        bot_mention_ids=[1],
    )


def test_choose_responder_picks_lowest_mentioned_bot_id():
    common = dict(
        is_self_primary=False,
        is_dm=False,
        bot_mention_ids=[900, 100, 500],
    )
    assert choose_responder(self_id=100, **common)
    assert not choose_responder(self_id=500, **common)
    assert not choose_responder(self_id=900, **common)


def test_choose_responder_reply_to_bot_only_referenced_bot():
    assert choose_responder(
        is_self_primary=False,
        is_dm=False,
        self_id=77,
        bot_mention_ids=[],
        ref_author_id=77,
        ref_is_bot=True,
    )
    assert not choose_responder(
        is_self_primary=True,
        is_dm=False,
        self_id=88,
        bot_mention_ids=[],
        ref_author_id=77,
        ref_is_bot=True,
    )


def test_choose_responder_fallback_primary():
    assert choose_responder(
        is_self_primary=True,
        is_dm=False,
        self_id=5,
        bot_mention_ids=[],
    )
    assert not choose_responder(
        is_self_primary=False,
        is_dm=False,
        self_id=6,
        bot_mention_ids=[],
    )


def test_parse_command_accepts_leading_mentions():
    assert parse_command("<@123> !clear") == ("!clear", "")
    assert parse_command("<@!123> <@456>   !persona  Ayu | cewek") == (
        "!persona",
        "Ayu | cewek",
    )
    assert parse_command("!HUG @999 prompt: erat") == ("!hug", "@999 prompt: erat")


def test_parse_command_ignores_non_commands():
    assert parse_command("halo <@123> apa kabar") is None
    assert parse_command("") is None
