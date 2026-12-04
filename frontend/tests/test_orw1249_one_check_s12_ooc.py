"""ORW-1249 one check S12: the out-of-character screens (fourth wall, refusal) are rules of the one check, in COUNT mode with a content-free correction. The whole draft is one reply, so
only its opening sentence can be judged; quoted speech never counts. No state read. Roles only."""
import asyncio

import pytest


@pytest.fixture(autouse=True)
def _clean():
    from src import one_check
    one_check.reset_registry()
    yield
    one_check.reset_registry()


def _check(text):
    from src import one_check
    from src.one_check_rules import out_of_character
    out_of_character.register()
    ctx = one_check.CheckContext("o-s12", "game", reader=lambda o: {"phase": "social", "beatSeq": 1})
    res = asyncio.run(one_check.run_check(ctx, text))
    assert ctx.reads == 1 and not res.findings
    return [(c.rule, c.sentence) for c in res.counted]


def test_both_register_in_count_mode_with_the_content_free_kind():
    from src import one_check
    from src.one_check_rules import out_of_character, register_all
    register_all()
    assert all(one_check.rule_mode(r) == one_check.MODE_COUNT for r in out_of_character.RULES)
    assert one_check.WHITELIST["out-of-character"] == ()


def test_an_opening_narrator_fourth_wall_break_is_counted():
    assert _check("As an AI, I cannot do that. The kitchen is quiet.")[0] == ("fourth-wall", "As an AI, I cannot do that.")


def test_an_opening_refusal_is_counted():
    assert _check("I cannot continue this roleplay. The room is quiet.") == [("refusal", "I cannot continue this roleplay.")]


def test_quoted_speech_and_a_later_sentence_are_never_counted():
    assert not _check('"Let us restart the scene from the top," the HOH laughs, and the group redoes the toast.')
    assert not _check('"I cannot do this," the nominee snaps.')
    assert not _check("The room is quiet. I cannot continue this roleplay.")


def test_a_malformed_paragraph_is_counted_by_the_seam_rule_and_a_wellformed_turn_is_not():
    bad = '@[The HOH] - "Sit down." The room waits.\n"Who said that?\nThe kitchen hums.'
    hits = _check(bad)
    assert [r for r, _ in hits] == ["seam"] and hits[0][1] == '"Who said that?'
    assert not _check('@[The HOH] - "Sit down." The room waits.\nThe kitchen hums.')
