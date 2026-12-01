"""ORW-1209 / ORW-1208 / ORW-1210 / ORW-1211 - reply guards must not delete harmless prose.

* zero-clocks sentence guard: a figurative / hypothetical "at two in the morning" is not a statement of the current clock, and the guard never runs on casting replies.
* no game-state guard (outcome, scene breaker, headcount) runs on a casting reply: there is no game yet.
* pre-ceremony vote-result patterns ("one short", "the majority", "nine to five") need vote context.
* "nobody in particular" is not a room-emptiness claim; "the kitchen is empty" still is.
Invented lines only."""
import asyncio
import importlib

import pytest

chat_helpers = importlib.import_module("routes.chat_helpers")

PRE = {"phase": "premiere"}


@pytest.fixture
def zc_on(monkeypatch):
    import src.settings as st
    real = st.get_setting
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: True if k == "zero_clocks" else real(k, d))


@pytest.mark.parametrize("line", [
    "When you're standing in the kitchen at two in the morning, do you do it?",
    "Ask me at three in the morning when the beds are gone.",
    "We talked until four in the morning last night.",
    "The version you'd tell yourself at one in the morning when the phone is off.",
    "She laughs at a bar at one in the morning.",
])
def test_figurative_clock_phrase_is_not_dropped(zc_on, line):
    assert chat_helpers.sentence_states_zero_clock_time(line) is False


@pytest.mark.parametrize("line", ["Three in the morning, and the hallway is silent.", "It's 6:15 and nobody is up.", "At three in the morning the house is dark."])
def test_current_clock_statement_is_still_dropped(zc_on, line):
    assert chat_helpers.sentence_states_zero_clock_time(line) is True


def test_casting_reply_never_runs_the_clock_guard(zc_on):
    chat_helpers._FRAMED_PRE_GAME["casting-user"] = True
    try:
        assert chat_helpers.sentence_states_zero_clock_time("It's 6:15 and quarter past eight.", owner="casting-user") is False
        assert chat_helpers.sentence_states_zero_clock_time("It's 6:15.", owner="other-user") is True
    finally:
        chat_helpers._FRAMED_PRE_GAME.pop("casting-user", None)


def test_pre_game_flag_helper():
    chat_helpers._FRAMED_PRE_GAME["casting-user"] = True
    try:
        assert chat_helpers.is_framed_pre_game("casting-user") is True
        assert chat_helpers.is_framed_pre_game("other-user") is False
    finally:
        chat_helpers._FRAMED_PRE_GAME.pop("casting-user", None)


HYPO = "You're in the house, three weeks in, and it's turned on you - your name's on the block, the votes aren't there. What do you do?"


def test_casting_reply_skips_outcome_guard(zc_on):
    from src import agent_loop as al
    chat_helpers._FRAMED_PRE_GAME["casting-user"] = True
    try:
        out = asyncio.get_event_loop().run_until_complete(al._pre_emission_outcome_guard(HYPO + " At two in the morning, he says. It's 6:15.", "casting-user"))
        assert out == HYPO + " At two in the morning, he says. It's 6:15."
    finally:
        chat_helpers._FRAMED_PRE_GAME.pop("casting-user", None)


def test_casting_reply_skips_scene_breaker():
    chat_helpers._FRAMED_PRE_GAME["casting-user"] = True
    try:
        assert asyncio.get_event_loop().run_until_complete(chat_helpers.screen_streamed_scene_break("casting-user", "The vote is unanimous: the nominee is evicted.")) is None
    finally:
        chat_helpers._FRAMED_PRE_GAME.pop("casting-user", None)


@pytest.mark.parametrize("line", [
    "She does laugh - one short, blunt syllable.",
    "Then it comes out - one short, dry bark of it.",
    "He gives a short laugh, one short and sharp.",
    "We came up one short on chairs.",
    "The majority of the room is still by the door.",
    "It's unanimous, then: pizza.",
    "I worked nine to five at a bank.",
    "Give it two to three days.",
    "My sister is going home to Tulsa for the holidays.",
])
def test_vote_lookalikes_do_not_trip_premiere_breaker(line):
    assert chat_helpers._unbacked_outcome_absent(line, PRE) is None


@pytest.mark.parametrize("line", [
    "The vote is unanimous: the nominee is evicted.",
    "The ballots are in and it comes up one vote short.",
    "With the tally at four to two, the majority wants the nominee out.",
])
def test_real_vote_results_still_trip_premiere_breaker(line):
    assert chat_helpers._unbacked_outcome_absent(line, PRE)


def test_one_short_with_verb_still_matches_result_regex():
    assert chat_helpers._CLAIM_EVICT_RESULT_RE.search("the nominee comes up one short")
    assert chat_helpers._CLAIM_EVICT_RESULT_RE.search("they fell one vote short")
    assert not chat_helpers._CLAIM_EVICT_RESULT_RE.search("one short, dry bark of it")


@pytest.mark.parametrize("line", [
    "@[Role] - He comes in off the hallway still mid-sentence to nobody in particular.",
    "Nobody in this kitchen was going to say it first.",
    "In the lounge, nobody in their right mind would sit that close.",
    "From the kitchen she calls that no one in charge of dinner showed up.",
])
def test_nobody_idiom_is_not_an_empty_room_claim(line):
    assert chat_helpers._empty_room_claims(line) == []


@pytest.mark.parametrize("line", ["There's nobody in the kitchen.", "The kitchen is empty.", "Nobody is in the hallway."])
def test_real_empty_room_claims_still_caught(line):
    assert chat_helpers._empty_room_claims(line)


# ---- the sibling paths use the same context rule (ORW-1211) ----
LOOKALIKES = [
    "The majority of the room is still by the door.",
    "It's unanimous, then: pizza.",
    "I worked nine to five at a bank.",
    "It was one short, dry laugh.",
    "My sister is going home to Tulsa for the holidays.",
]
TRUE_CASES = ["The vote is unanimous.", "She was voted out five to two.", "The majority votes to evict the nominee."]


@pytest.mark.parametrize("line", LOOKALIKES)
def test_hard_drop_rail_ignores_lookalikes(line):
    assert chat_helpers._sentence_has_chyron_covered_claim(line) is False


@pytest.mark.parametrize("line", ["Nine to four.", "That's the majority."])
def test_cheap_gate_still_asks_for_a_board_read_on_a_bare_tally(line):
    """The sync gate only triggers a board-verified check, so a bare tally still reaches it (the eviction phase needs that)."""
    assert chat_helpers._sentence_has_closed_set_claim(line) is True


@pytest.mark.parametrize("line", TRUE_CASES)
def test_hard_drop_rail_and_gate_still_catch_vote_claims(line):
    assert chat_helpers._sentence_has_chyron_covered_claim(line) is True
    assert chat_helpers._sentence_has_closed_set_claim(line) is True


def test_going_home_tonight_is_still_an_eviction_claim():
    assert chat_helpers._sentence_has_chyron_covered_claim("She is going home tonight.") is True


@pytest.mark.parametrize("line", LOOKALIKES)
def test_overclaim_detector_and_strip_ignore_lookalikes(line):
    loop = asyncio.get_event_loop()
    assert loop.run_until_complete(chat_helpers._detect_ungrounded_overclaim("u", line, set())) == (None, None)
    out = loop.run_until_complete(chat_helpers.strip_ungrounded_closed_set("u", line))
    assert out[0] == line


def test_past_perfect_figurative_clock_is_not_dropped(zc_on):
    assert chat_helpers.sentence_states_zero_clock_time("Because you've been awake at four in the morning with people.") is False
    assert chat_helpers.sentence_states_zero_clock_time("She has been up at two in the morning.") is False


@pytest.mark.parametrize("line", ["It is two in the morning.", "The clock on the wall says two in the morning."])
def test_present_clock_statements_still_dropped(zc_on, line):
    assert chat_helpers.sentence_states_zero_clock_time(line) is True


@pytest.mark.parametrize("line", ["At two in the morning the house has gone quiet.", "At three in the morning the kitchen was empty."])
def test_scene_clock_statements_with_plain_verbs_still_dropped(zc_on, line):
    assert chat_helpers.sentence_states_zero_clock_time(line) is True
