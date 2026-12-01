"""ORW-1208/1209/1210/1211 - reply guards deleted real narration on idioms (prod 2026-11-26..12-01: 26 of 141 replies lost text). Each prod sentence below FAILS on origin/main
and passes now; each positive control proves the real violation is still caught. Pure functions plus the pre-emission guard; no engine, no model."""
import asyncio
import importlib

import pytest

ch = importlib.import_module("routes.chat_helpers")


@pytest.fixture(autouse=True)
def _clean_cuts():
    try:
        from src import guard_cuts
    except ImportError:  # origin/main has no guard_cuts: the audit tests below then fail by themselves
        yield
        return
    guard_cuts.reset_for_tests()
    yield
    guard_cuts.reset_for_tests()


def _guard(text, owner="u1208"):
    from src import agent_loop as al
    return asyncio.new_event_loop().run_until_complete(al._pre_emission_outcome_guard(text, owner))


# ---- ORW-1209: zero-clock idioms --------------------------------------------------------------------
PROD_CLOCK_IDIOMS = [
    "When you're standing in the kitchen at two in the morning, with nobody watching and the cameras off, do you do it?",  # 12-01 01:37 casting, closing question
    "Give me the version you'd tell yourself at two in the morning when the phone's off.",  # 12-01 01:30 casting
    "Ask me at two in the morning when the beds are gone.",  # 12-01 01:50 narrator
    "Ten to one she folds by Friday.",
    "We talked until three in the morning last night.",
]


@pytest.mark.parametrize("sentence", PROD_CLOCK_IDIOMS)
def test_clock_idioms_are_not_clock_readings(sentence):
    from src.zero_clocks import sentence_states_zero_clock_time_raw
    assert not sentence_states_zero_clock_time_raw(sentence)


@pytest.mark.parametrize("sentence", ["It's two in the morning.", "Three in the morning, and the hallway is silent.", "It's ten to one.", "At 3am the house is dark.", "It's eight-thirty."])
def test_real_clock_readings_still_match(sentence):
    from src.zero_clocks import sentence_states_zero_clock_time_raw
    assert sentence_states_zero_clock_time_raw(sentence)


def test_casting_interview_keeps_a_clock_reading_and_its_closing_question(monkeypatch):
    from src import agent_loop as al
    text = "Last thing. It's two in the morning and the kitchen is dark. And does it cost you anything?"
    tok = al._TURN_IS_CASTING.set(True)
    try:
        assert _guard(text) == text  # no house clock before the game starts: nothing dropped
    finally:
        al._TURN_IS_CASTING.reset(tok)


def test_live_game_still_drops_a_clock_reading_and_records_the_cut():
    from src import guard_cuts
    out = _guard("The kettle clicks off. It's two in the morning. She stays on the couch.")
    assert "two in the morning" not in out and "kettle" in out and "couch" in out
    snap = guard_cuts.snapshot()
    assert snap["zero-clock"]["cuts"] == 1 and snap["zero-clock"]["chars"] == len(" It's two in the morning.") or snap["zero-clock"]["chars"] > 0


def test_cache_says_not_started_keeps_the_sentence(monkeypatch):
    from src import agent_loop as al
    monkeypatch.setattr(al, "_game_known_not_started", lambda owner: True)
    text = "It's 8:15 in the morning."
    assert _guard(text) == text


# ---- ORW-1210: "nobody in particular" is not "the hallway is empty" -----------------------------------
@pytest.mark.parametrize("sentence", [
    "@[Dre] - He comes in off the hallway still mid-sentence to nobody in particular.",
    "Nobody in this kitchen was going to be the one to say it.",
    "In the lounge, nobody in their right mind would sit that close.",
    "From the kitchen she calls that no one is in charge of dinner.",
    "Dustin crosses the living room with an empty glass.",
    "She leans in the kitchen doorway, mug empty.",
    "He walks the hallway with that vacant stare.",
])
def test_idioms_are_not_empty_room_claims(sentence):
    assert ch._empty_room_claims(sentence) == []


@pytest.mark.parametrize("sentence,room", [
    ("There's nobody in the kitchen.", "kitchen"),
    ("The kitchen is empty.", "kitchen"),
    ("The hallway is completely empty.", "hallway"),
    ("An empty kitchen greets you.", "kitchen"),
    ("The kitchen, the living room, the dining room - all of them empty.", "dining-room"),
])
def test_real_empty_room_claims_still_match(sentence, room):
    assert any(room in c.rooms for c in ch._empty_room_claims(sentence))


# ---- ORW-1211: "one short, dry bark" is not an eviction vote -------------------------------------------
PROD_VOTE_IDIOMS = [
    "Somebody laughs before the laugh gets out - one short, dry bark of it.",
    "The majority of the room is still by the door.",
    "It's unanimous, then: pizza.",
    "We came up one short on chairs.",
    "I worked nine to five for six years.",
    "Give it two to three days.",
]


@pytest.mark.parametrize("sentence", PROD_VOTE_IDIOMS)
def test_vote_idioms_do_not_cut_a_premiere_scene(sentence):
    assert ch._unbacked_outcome_absent(sentence, {"phase": "premiere"}) is None
    assert not ch._sentence_has_chyron_covered_claim(sentence)


@pytest.mark.parametrize("sentence", [
    "The vote is unanimous: Dre is evicted.",
    "She comes up one vote short.",
    "By a vote of five to two, Dre is evicted.",
    "That's the majority.",
    "Three votes to evict, and Sam is out by the majority of the house vote.",
])
def test_real_vote_results_are_still_caught(sentence):
    assert ch._unbacked_outcome_absent(sentence, {"phase": "premiere"}) or ch._sentence_has_chyron_covered_claim(sentence)


def test_rest_of_scene_survives_the_dry_bark_sentence():
    text = "Somebody laughs before the laugh gets out - one short, dry bark of it. Then they answer you."
    assert _guard(text) == text


# ---- ORW-1208: every cut is recorded without the text, a cut question asks for a correction --------------
def test_record_cut_logs_hash_and_chars_not_text(caplog):
    from src import guard_cuts
    import logging
    with caplog.at_level(logging.DEBUG):
        guard_cuts.record_cut("unit", "Secret narration sentence.", "u1")
    joined = " ".join(r.getMessage() for r in caplog.records)
    assert "guard=unit" in joined and guard_cuts.sentence_hash("Secret narration sentence.") in joined and "chars=26" in joined
    assert "Secret narration" not in joined
    assert guard_cuts.snapshot()["unit"] == {"cuts": 1, "chars": 26}


def test_a_cut_question_is_flagged_once_for_a_correction():
    from src import guard_cuts
    guard_cuts.record_cut("unit", "Do you do it?", "u2")
    assert guard_cuts.take_question_cut("u2") is True
    assert guard_cuts.take_question_cut("u2") is False
    guard_cuts.record_cut("unit", "A plain statement.", "u2")
    assert guard_cuts.take_question_cut("u2") is False
