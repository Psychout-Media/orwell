"""ORW-1208/1209/1210/1211 (guardport) - gaps left after the first guard fix. Invented lines only."""
import asyncio
import importlib

import pytest

ch = importlib.import_module("routes.chat_helpers")


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


@pytest.fixture
def casting():
    from src import agent_loop as al
    tok = al._TURN_IS_CASTING.set(True)
    yield
    al._TURN_IS_CASTING.reset(tok)


# ---- 1. no game-state guard runs on a casting reply (there is no game yet) ----
VOTE_Q = "You're in the house, three weeks in, and your name's on the block. The vote is unanimous: you are evicted. What do you do?"


def test_casting_reply_skips_the_outcome_guard(casting):
    from src import agent_loop as al
    assert _run(al._pre_emission_outcome_guard(VOTE_Q, "u-gp")) == VOTE_Q


def test_casting_reply_skips_the_scene_breaker(casting):
    assert _run(ch.screen_streamed_scene_break("u-gp", "The vote is unanimous: the nominee is evicted.")) is None


def test_casting_reply_skips_the_headcount_wall(casting):
    t = "The kitchen is empty. Nobody is in the hallway."
    assert _run(ch.screen_headcount_wall("u-gp", t)) == t


def test_live_game_outcome_guard_still_drops_the_same_vote_claim(monkeypatch):
    from src import agent_loop as al

    async def board_contradicts(user, sentence):  # ORW-1303: the engine answers; the pattern alone never cuts
        return False
    monkeypatch.setattr(ch, "screen_streamed_outcome", board_contradicts)
    assert _run(al._pre_emission_outcome_guard(VOTE_Q, "u-gp")) != VOTE_Q


# ---- 2. past-perfect figurative clocks ----
@pytest.mark.parametrize("line", [
    "She had been up at two in the morning every night that week.",
    "Because you've been awake at four in the morning with people.",
    "He has been up since six in the morning.",
    "By then it had gone eleven in the morning, she said.",
])
def test_past_perfect_clock_phrase_is_not_a_clock_reading(line):
    from src.zero_clocks import sentence_states_zero_clock_time_raw
    assert not sentence_states_zero_clock_time_raw(line)


@pytest.mark.parametrize("line", ["It is two in the morning.", "At two in the morning the house has gone quiet.", "Three in the morning, and the hallway is silent."])
def test_present_clock_reading_still_matches(line):
    from src.zero_clocks import sentence_states_zero_clock_time_raw
    assert sentence_states_zero_clock_time_raw(line)


# ---- 3. a bare tally is still a question the engine answers (the cheap gate asks the board; the board decides) ----
def test_bare_tally_is_asked_of_the_board():
    assert ch._sentence_has_closed_set_claim("Nine to four.")


def test_bare_tally_is_judged_against_the_engines_count():
    sig = {"phase": "eviction", "evicted": None, "ballotCounts": [9, 4]}
    assert ch._narration_claims_outcome("Nine to four.", sig, sig) is None  # the engine's own count: not a claim
    assert ch._narration_claims_outcome("Nine to two.", sig, sig)  # a wrong count is a claim


def test_a_place_then_a_clock_phrase_is_a_scene_habit_not_the_house_clock():
    from src.zero_clocks import sentence_states_zero_clock_time_raw as f
    assert not f("She laughs at a bar at one in the morning.")
    assert f("At two in the morning the house has gone quiet.")
