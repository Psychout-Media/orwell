"""ORW-408: binding deals and a house meeting's answer are pre-display hard facts. A reply that contradicts the engine on either is held and quietly redone once with the engine's fact named,
never cut silently. Also: the check's state carries the deals, alliances and house it reads (it used to be handed a copy without them). Roles only, stubbed engine, no network."""
import asyncio

import pytest

from src import engine_read_cache as erc
from src import predisplay_check as pc
from test_orw408_sentence_rewrite import CLEAN_A, TAIL, _drive, _rewrite_on  # noqa: F401

DEAL = "binding-deal"
MEET = "meeting-answer"
HOUSE = [{"id": "a", "name": "Ana Reed", "status": "active"}, {"id": "b", "name": "Bo Lane", "status": "active"}, {"id": "c", "name": "Cy Hart", "status": "active"}]


def _deal(who_id, who, status="open"):
    return {"id": "d-" + who_id, "parties": [{"id": "player", "name": "Player Role"}, {"id": who_id, "name": who}], "kind": "safety", "terms": "keep each other safe", "status": status}


BOARD = {"house": HOUSE, "deals": [_deal("a", "Ana Reed")]}


def _facts(text, state, **kw):
    return [c.fact for c in pc.conflict_details(text, state, zero_clocks=False, **kw)]


# ── binding deals ───────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    "You think about your deal with Bo Lane.",
    "The deal you struck with Bo Lane still holds.",
    "You and Bo Lane shook on a final two deal last night.",
    "Bo Lane's deal with you is the only thing keeping you calm.",
])
def test_a_deal_with_someone_the_player_holds_none_with_is_a_conflict(text):
    assert DEAL in _facts(text, BOARD)


def test_the_correction_names_the_deals_the_player_really_holds():
    hit = [c for c in pc.conflict_details("You think about your deal with Bo Lane.", BOARD, zero_clocks=False) if c.fact == DEAL][0]
    line = pc._correction_line(hit)
    assert "no deal with Bo Lane" in line and "Ana Reed" in line


@pytest.mark.parametrize("text", [
    "Bo Lane broke your deal in front of everyone.",
    "Your deal with Ana Reed is off.",
])
def test_a_standing_deal_narrated_as_broken_is_a_conflict(text):
    state = {"house": HOUSE, "deals": [_deal("a", "Ana Reed"), _deal("b", "Bo Lane", "kept")]}
    assert DEAL in _facts(text, state)


@pytest.mark.parametrize("text", [
    "You think about your deal with Ana Reed.",                    # held
    "Bo Lane broke your deal in front of everyone.",               # broken on the board too
    'Bo Lane leans in. "Remember your deal with Cy Hart?"',       # quoted talk is a character speaking
    "Maybe you could make a deal with Cy Hart.",                   # a modal
    "Will you strike a deal with Cy Hart?",                        # a question
    "You have no deal with Cy Hart.",                              # a negation
    "Cy Hart offers you a deal.",                                  # an offer, not a deal
])
def test_held_quoted_hedged_and_matching_deals_are_not_conflicts(text):
    state = {"house": HOUSE, "deals": [_deal("a", "Ana Reed"), _deal("b", "Bo Lane", "broken")]}
    assert DEAL not in _facts(text, state)


def test_a_deal_this_turn_committed_is_backed_before_the_board_shows_it(monkeypatch):
    from src import claim_commit
    monkeypatch.setattr(claim_commit, "committed", lambda owner, tools: "makeDeal" in tools)
    assert DEAL not in _facts("You and Cy Hart shook on a deal.", BOARD, owner="u1")


def test_no_deals_on_the_board_means_no_deal_check():
    assert DEAL not in _facts("You think about your deal with Bo Lane.", {"house": HOUSE})


# ── a house meeting's answer ────────────────────────────────────────────────────────────────────────────────────────

def _meeting(answer=None, accused="Bo Lane", **kw):
    m = {"caller": "Ana Reed", "accused": accused, "claim": {"kind": "lied", "subject": accused}}
    if answer:
        m["answer"] = answer
    m.update(kw)
    return {"house": HOUSE, "houseMeetingHeard": m}


@pytest.mark.parametrize("answer,text", [
    ("deny", "Bo Lane admits it, quietly."),
    ("deny", "Bo Lane finally confesses to the whole house."),
    ("deny", "Bo Lane, cornered by the stares, comes clean."),
    ("admit", "Bo Lane flatly denies it."),
    ("redirect", "Bo Lane admits it."),
    ("redirect", "Bo Lane denies it."),
])
def test_the_accused_voiced_against_the_engines_answer_is_a_conflict(answer, text):
    assert MEET in _facts(text, _meeting(answer))


@pytest.mark.parametrize("answer,text", [
    ("deny", "Bo Lane denies it."),
    ("admit", "Bo Lane admits it."),
    ("deny", "Bo Lane refuses to admit anything."),
    ("deny", "Bo Lane doesn't admit it."),
    ("deny", "Will Bo Lane admit it?"),
    ("deny", '"I admit nothing," Bo Lane says.'),
    ("deny", "Ana Reed admits she was surprised."),   # not the accused
])
def test_the_accused_voiced_with_the_engines_answer_or_not_at_all_is_not_a_conflict(answer, text):
    assert MEET not in _facts(text, _meeting(answer))


def test_answering_for_the_player_while_the_accusation_stands_is_a_conflict():
    state = _meeting(None, accused="Player Role", awaitingAnswer=True)
    assert MEET in _facts("You deny it flatly.", state)
    assert MEET in _facts("You admit it.", state)
    assert MEET not in _facts("Everyone waits for your answer.", state)


def test_the_meeting_correction_states_the_fixed_answer():
    hit = [c for c in pc.conflict_details("Bo Lane admits it.", _meeting("deny"), zero_clocks=False) if c.fact == MEET][0]
    assert "Bo Lane DENIED it" in pc._correction_line(hit)


# ── the check's state carries what it reads ──────────────────────────────────────────────────────────────────────────

@pytest.fixture
def _cache(monkeypatch):
    erc.clear()
    pc._READ_BACKOFF.clear()
    monkeypatch.setenv("ORWELL_STATE_CACHE_TTL_MS", "400")
    monkeypatch.setattr("src.zero_clocks.zero_clocks_on", lambda: False)
    yield
    erc.clear()


def test_the_bounded_read_keeps_deals_meeting_alliances_and_house(monkeypatch, _cache):
    from src import orwell_engine as oe
    full = {"started": True, "house": HOUSE, "deals": [_deal("a", "Ana Reed")], "alliances": [{"name": "The Porch", "members": [{"id": "player", "name": "Player Role"}]}],
            "alliancePitches": [], "houseMeetingHeard": _meeting("deny")["houseMeetingHeard"], "secretThing": 1}

    async def get(user=None, timeout=None):
        return dict(full)
    monkeypatch.setattr(oe, "get_game_state", get)
    state, why = asyncio.new_event_loop().run_until_complete(pc._usable_state("u408"))
    assert why == "" and {"deals", "houseMeetingHeard", "alliances", "alliancePitches", "house"} <= set(state) and "secretThing" not in state
    facts = asyncio.new_event_loop().run_until_complete(pc.check_and_count("You think about your deal with Bo Lane. Bo Lane admits it.", "u408"))
    assert DEAL in facts and MEET in facts


def test_a_reference_to_a_standing_deal_is_backed_through_the_real_read(monkeypatch, _cache):
    """ORW-1190's rule (a deal the player already holds backs "the deal is sealed") needs `deals` in the state the check is handed."""
    from src import orwell_engine as oe

    async def get(user=None, timeout=None):
        return {"started": True, "house": HOUSE, "deals": [_deal("a", "Ana Reed")]}
    monkeypatch.setattr(oe, "get_game_state", get)
    facts = asyncio.new_event_loop().run_until_complete(pc.check_and_count("Your deal is sealed.", "u408b"))
    assert "claim-deal" not in facts


# ── through the real loop: held and redone, never shown ─────────────────────────────────────────────────────────────

BAD_DEAL = "You think about your deal with Bo Lane. "
BAD_MEET = "Bo Lane admits it, quietly. "
REDO = "The kitchen hums along without you. "


@pytest.mark.parametrize("bad,state,expect", [
    (BAD_DEAL, BOARD, "no deal with Bo Lane"),
    (BAD_MEET, _meeting("deny"), "Bo Lane DENIED it"),
])
def test_a_contradicting_sentence_never_reaches_the_player_and_is_redone_with_the_reason(monkeypatch, bad, state, expect):
    emitted, cont, stored, _ = _drive(monkeypatch, rounds_scripts=[{"deltas": [CLEAN_A, bad, TAIL]}], redo=REDO.strip(), state=state, hold_off=True)
    assert bad.strip() not in emitted and TAIL.strip() not in emitted
    assert emitted.strip() == (CLEAN_A + REDO).strip() and stored[0] == emitted.strip()
    assert len(cont) == 1 and expect in cont[0][-1]["content"]
