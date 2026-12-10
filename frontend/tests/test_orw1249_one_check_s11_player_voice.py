"""ORW-1249 one check S11: the player-voice net is a rule of the one check with a content-free correction (live since ORW-1253: a go-live rule; the shape tests below run it count-only). It judges the whole draft with the player's own message the
turn carries into the check, and reads no state. Roles only."""
import asyncio

import pytest

MSG = "How was your morning?"


@pytest.fixture(autouse=True)
def _count_only(player_voice_count_only):
    yield


@pytest.fixture(autouse=True)
def _clean():
    from src import one_check
    one_check.reset_registry()
    yield
    one_check.reset_registry()


def _check(text, msg=MSG):
    from src import one_check
    from src.one_check_rules import player_voice
    player_voice.register()
    ctx = one_check.CheckContext("o-s11", "game", reader=lambda o: {"phase": "social", "beatSeq": 1})
    ctx.player_msg = msg
    res = asyncio.run(one_check.run_check(ctx, text))
    assert ctx.reads == 1 and not res.findings
    return [(c.rule, c.sentence) for c in res.counted]


def test_registers_count_mode_in_its_table_with_the_content_free_kind_and_acts_only_through_the_go_live_list(monkeypatch):
    from src import one_check
    from src.one_check_rules import player_voice, register_all
    register_all()
    assert one_check.RULE_MODES[player_voice.RULE] == one_check.MODE_COUNT and one_check.WHITELIST["player-voice"] == ()
    assert one_check.rule_mode(player_voice.RULE) == one_check.MODE_COUNT  # this file's fixture: not in the go-live list
    monkeypatch.setattr(one_check, "go_live_rules", lambda: ("player-voice",))
    assert one_check.rule_mode(player_voice.RULE) == one_check.MODE_FINDING  # ORW-1253: in the list (the shipped default), it asks for the rewrite


def test_an_act_written_for_the_player_is_counted_and_ordinary_prose_is_not():
    assert _check("The kettle whistles. You promise B your vote.") == [("player-voice", "You promise B your vote.")]
    assert not _check("You wave off the steam as the kettle whistles.")


def test_the_player_typing_the_act_makes_it_theirs():
    assert not _check("You walk to the couch and sit down.", msg="I walk to the couch and sit.")


def test_no_player_message_counts_nothing():
    assert not _check("You promise B your vote.", msg="")


def test_the_turn_hands_the_player_message_to_the_check():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    assert "tail=_oc_tail, player_msg=_pv_msg))" in root.joinpath("src", "agent_loop.py").read_text()
    assert 'c.player_msg = str(player_msg or "")' in root.joinpath("src", "one_check_turn.py").read_text()
