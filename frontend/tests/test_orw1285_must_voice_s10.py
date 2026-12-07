"""World first, slice S10 (ORW-1285): the world block's must-voice arrivals and departures are checked before display, in the one check, and rewritten once. A second miss never turns the reply
into the plain line: the draft (or the rewrite) stands. Invented role names only; stubbed model and engine."""
import asyncio

import pytest

import src.agent_tools  # noqa: F401  (the app loads it before tool_parsing, which the rewrite path imports; imported alone first, the two import each other in a circle)
from test_a2_presence_wall import _house, _state
from src import one_check, one_check_turn as oct, world_first_turn as wft
from src.one_check_rules import must_voice as mv

pytestmark = pytest.mark.usefixtures("converted_rules_promoted")

A, B, C, D = "Alpha Ash", "Bravo Birch", "Charlie Cove", "Delta Dune"  # distinct surnames: a shared one would name every one of them
BOARD = dict(_state("living-room", present=[A, B], house=_house(active=[A, B, C, D])), beatSeq=4)
MSGS = [{"role": "user", "content": "hi"}]


@pytest.fixture(autouse=True)
def _clean():
    one_check.reset_registry()
    yield
    one_check.reset_registry()
    for k in ("o", "o2", "o3"):
        wft.clear(k, k)


def _items(owner, *items):
    wft.stash_block(owner, owner, {"worldBlock": "THIS TURN: what the player can perceive (engine)", "worldBlockItems": {"mustVoice": list(items), "wakes": []}})


# ---- the predicates ---------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_an_arrival_is_voiced_by_a_name_with_a_cue_here_or_in_the_next_sentence():
    assert not mv.arrival_unvoiced(f"{A} walks in from the yard.", A)
    assert not mv.arrival_unvoiced(f"{A} is back. She comes in and drops onto the couch.", A)
    assert mv.arrival_unvoiced(f"{A} laughs at the joke.", A)  # named, never shown arriving
    assert mv.arrival_unvoiced("The kitchen is quiet.", A)  # never named
    assert not mv.arrival_unvoiced(f"{A.split()[0]} slips in through the side door.", A)  # the first name is enough


def test_someone_who_arrived_asleep_is_voiced_by_being_named():
    assert not mv.arrival_unvoiced(f"{C} is curled up asleep on the far bed.", C, asleep=True)
    assert mv.arrival_unvoiced("The room is dark.", C, asleep=True)


def test_a_departure_uses_the_exit_checks_own_predicate():
    items = [{"name": B, "kind": "departure"}]
    assert mv.missed_items(f"{B} heads out to the yard.", items) == []
    assert mv.missed_items(f"{B} stays quiet.", items) == items


def test_a_group_is_voiced_when_any_member_is():
    items = [{"name": A, "kind": "arrival", "groupId": "g1"}, {"name": C, "kind": "arrival", "groupId": "g1"}, {"name": D, "kind": "arrival"}]
    assert mv.missed_items(f"{A} and the others pile in, laughing.", items) == [items[2]]


# ---- the rule in the frame --------------------------------------------------------------------------------------------------------------------------------------------------------

def _ctx(owner):
    return one_check.CheckContext(owner, "game", reader=lambda o: BOARD)


def test_a_missed_arrival_is_a_finding_on_the_first_check_and_only_counted_on_the_second():
    mv.register()
    _items("o", {"name": A, "kind": "arrival"})
    first = asyncio.run(one_check.run_check(_ctx("o"), f"{A} grins at you."))
    assert [f.rule for f in first.findings] == ["must-voice"]
    f = first.findings[0]
    assert f.sentence == "" and A in f.correction and "arriving" in f.correction
    again = asyncio.run(one_check.run_check(_ctx("o"), f"{A} grins at you.", attempt=1))
    assert again.result == one_check.RESULT_PASS and not again.findings and [c.rule for c in again.counted] == ["must-voice"]


def test_no_block_this_turn_no_findings():
    mv.register()
    res = asyncio.run(one_check.run_check(_ctx("o2"), "The kitchen is quiet."))
    assert res.result == one_check.RESULT_PASS and not res.findings


def test_the_rewrite_note_lists_an_omission_apart_from_contradicted_sentences():
    mv.register()
    _items("o", {"name": B, "kind": "departure"})
    res = asyncio.run(one_check.run_check(_ctx("o"), f"{B} nods."))
    note = one_check.rewrite_messages(MSGS, f"{B} nods.", res.findings)[-1]["content"]
    assert "leaves out what the game says happened in the room this turn" in note and B in note and "left the room this turn" in note
    assert "These sentences of your reply contradict" not in note  # nothing in the draft is wrong


def test_a_name_not_handed_over_never_reaches_a_correction():
    def rogue(text, snap, ctx):
        return [one_check.Hit(0, (0, 0), "", key="arrived", subject="Someone Invented")]
    one_check.register_rule("rogue", "must-voice", rogue, mode=one_check.MODE_FINDING)
    _items("o", {"name": A, "kind": "arrival"})
    res = asyncio.run(one_check.run_check(_ctx("o"), "Quiet."))
    assert all("Someone Invented" not in f.correction for f in res.findings)


# ---- the turn: rewritten once, never the plain line for an omission alone ---------------------------------------------------------------------------------------------------------

def _turn(owner, draft, reply="", exc=None):
    calls = []

    async def rewrite(msgs):
        calls.append(msgs)
        if exc:
            raise exc
        return reply
    v = asyncio.run(oct.check_turn(owner, draft, messages=MSGS, rewrite=rewrite, reader=lambda o: BOARD))
    return v, calls


def test_a_rewrite_that_voices_the_arrival_replaces_the_draft():
    _items("o3", {"name": A, "kind": "arrival"})
    v, calls = _turn("o3", f"{A} grins at you.", reply=f"{A} walks in from the yard and grins at you.")
    assert v.result == "rewritten" and A in v.text and len(calls) == 1


def test_a_rewrite_that_still_misses_it_is_shown_never_the_plain_line():
    _items("o3", {"name": A, "kind": "arrival"})
    v, calls = _turn("o3", f"{A} grins at you.", reply=f"{A} grins at you again.")
    assert v.result == "rewritten" and v.text == f"{A} grins at you again." and len(calls) == 1  # the miss is counted on the re-check, not a finding


def test_a_failed_rewrite_leaves_the_draft_standing():
    _items("o3", {"name": A, "kind": "arrival"})
    v, _ = _turn("o3", f"{A} grins at you.", exc=RuntimeError("model down"))
    assert v.result == "pass" and v.text is None and v.rewrite == 1


def test_a_voiced_turn_passes_with_no_rewrite():
    _items("o3", {"name": A, "kind": "arrival"}, {"name": B, "kind": "departure"})
    v, calls = _turn("o3", f"{A} walks in. {B} heads out to the yard.")
    assert v.result == "pass" and not calls
