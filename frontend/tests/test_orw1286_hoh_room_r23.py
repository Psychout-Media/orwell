"""ORW-1286 (TC-2.9 acceptance 5, R2-3): after a crown the world block hands the narrator the new HOH's room opened to the house and the photos and letter as must-voice items, and says while the
room stays open to the house. The one check (rule must-voice, mode once) rewrites a reply that leaves either out, or that calls the open room shut, locked or empty, with a specific correction;
a second miss is shown as it is, never the plain line. Real game-turn loop with a stubbed narrator and rewrite call; invented names only."""
import pytest

from test_a2_presence_wall import _house, _state
from test_one_check_wired import _clean, _on, _run, _rw  # noqa: F401  (the registry reset fixture rides along)
from src.one_check_rules import must_voice as mv

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off"), pytest.mark.usefixtures("converted_rules_promoted")]

ANA, BO = "Ana Reed", "Bo Lane"
BOARD = dict(_state("living-room", present=[ANA], house=_house(active=[ANA, BO])), beatSeq=3)
VOICED = (f"The whole house trails up the stairs to {BO}'s HOH room, where the photos from home and a letter from his sister wait on the bed. "
          f"{ANA} reads the letter over his shoulder.")


def _items(monkeypatch, hoh=BO, open_=True, must=("open", "letter")):
    from src import world_first_turn as wft
    monkeypatch.setattr(wft, "hoh_room_items", lambda owner: {"hoh": hoh, "open": open_, "mustVoice": list(must)})
    monkeypatch.setattr(wft, "must_voice_items", lambda owner: [])
    monkeypatch.setattr(wft, "must_voice_names", lambda owner: (set(), set()))


# ---- the predicates ------------------------------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,unvoiced", [
    (VOICED, False),
    ("Everyone piles into Bo's suite to see what the crown bought him.", False),
    ("The new HOH leads the house upstairs. Bo throws the door open.", False),
    ("Bo grins at you from across the kitchen.", True),
    ("The kitchen is quiet.", True),
])
def test_the_open_line_is_voiced_by_naming_the_hoh_with_the_room(text, unvoiced):
    assert mv.hoh_open_unvoiced(text, BO) is unvoiced


@pytest.mark.parametrize("text,claims", [
    ("The HOH room is still locked.", 1),
    (f"{BO.split()[0]}'s room sits empty while the house waits.", 1),
    ("Nobody has been up to the HOH suite yet; it is shut.", 1),
    ("The HOH room isn't locked any more.", 0),
    ("The kitchen is empty.", 0),
    ("The HOH room is full of people.", 0),
])
def test_a_shut_or_empty_claim_about_the_hoh_room_is_found_and_a_negated_one_is_not(text, claims):
    assert len(mv.hoh_room_shut_claims(text, BO)) == claims


# ---- the real loop ---------------------------------------------------------------------------------------------------------------------------------------------------------------
def test_a_reply_that_leaves_out_the_room_and_the_letter_is_rewritten_once_with_both_corrections(monkeypatch):
    _items(monkeypatch)
    _on(monkeypatch)
    calls = _rw(monkeypatch, VOICED)
    shown, _s, _e = _run(monkeypatch, [{"deltas": [f"{ANA} sets the kettle on. "]}], state=BOARD, owner="r23a")
    assert len(calls) == 1
    note = calls[0][-1]["content"]
    assert f"{BO} won Head of Household and their room was opened to the whole house" in note
    assert f"{BO}'s photos and letter from home were shown" in note
    assert shown.strip() == VOICED


def test_a_reply_that_calls_the_open_room_locked_is_rewritten_with_the_open_fact(monkeypatch):
    _items(monkeypatch, must=())
    _on(monkeypatch)
    fixed = f"{ANA} glances up the stairs, where the HOH room stands open to the house."  # names nobody who is not here (the presence check reads the rewrite too)
    calls = _rw(monkeypatch, fixed)
    shown, _s, _e = _run(monkeypatch, [{"deltas": [f"{ANA} sets the kettle on. The HOH room is still locked. "]}], state=BOARD, owner="r23b")
    assert len(calls) == 1
    assert f"{BO}'s HOH room is open to the house right now: it is not shut, locked or empty." in calls[0][-1]["content"]
    assert shown.strip() == fixed


def test_a_rewrite_that_still_misses_is_shown_as_it_is_never_the_plain_line(monkeypatch):
    _items(monkeypatch)
    _on(monkeypatch)
    still = f"{ANA} sets the kettle on and hums."
    calls = _rw(monkeypatch, still)
    shown, _s, _e = _run(monkeypatch, [{"deltas": [f"{ANA} sets the kettle on. "]}], state=BOARD, owner="r23c")
    assert len(calls) == 1 and shown.strip() == still


def test_a_reply_that_voices_both_is_released_with_no_rewrite(monkeypatch):
    _items(monkeypatch)
    _on(monkeypatch)
    calls = _rw(monkeypatch, "UNUSED")
    shown, _s, _e = _run(monkeypatch, [{"deltas": [VOICED]}], state=BOARD, owner="r23d")
    assert calls == [] and shown.strip() == VOICED


def test_with_no_hoh_room_item_nothing_is_judged(monkeypatch):
    from src import world_first_turn as wft
    monkeypatch.setattr(wft, "hoh_room_items", lambda owner: None)
    monkeypatch.setattr(wft, "must_voice_items", lambda owner: [])
    _on(monkeypatch)
    calls = _rw(monkeypatch, "UNUSED")
    draft = f"{ANA} sets the kettle on. The HOH room is still locked."
    shown, _s, _e = _run(monkeypatch, [{"deltas": [draft]}], state=BOARD, owner="r23e")
    assert calls == [] and shown.strip() == draft


def test_the_rewrite_note_carries_no_hidden_state(monkeypatch):
    """The wall: the correction is built from the whitelisted names only; no relationship number, mask, feeling or chance reaches it."""
    _items(monkeypatch)
    _on(monkeypatch)
    calls = _rw(monkeypatch, VOICED)
    _run(monkeypatch, [{"deltas": [f"{ANA} sets the kettle on. "]}], state=BOARD, owner="r23f")
    note = calls[0][-1]["content"]
    import re
    assert not re.search(r"affinity|threat|grudge|mask|acting|feeling|chance|resent|\d\.\d", note, re.I)


def test_the_engine_items_shape_reaches_the_check_through_the_stash():
    """The engine's `worldBlockItems.hohRoom` ({hoh, open, mustVoice}) as the moment prompt carries it; an unknown tag is dropped; no item, None."""
    from src import world_first_turn as wft
    wft.stash_block("s1286", "o1286", {"worldBlock": "THIS TURN", "worldBlockItems": {"mustVoice": [], "wakes": [], "hohRoom": {"hoh": BO, "open": True, "mustVoice": ["open", "letter", "detail"]}}})
    try:
        assert wft.hoh_room_items("o1286") == {"hoh": BO, "open": True, "mustVoice": ["open", "letter"]}
        wft.stash_block("s1286", "o1286", {"worldBlock": "THIS TURN", "worldBlockItems": {"mustVoice": [], "wakes": []}})
        assert wft.hoh_room_items("o1286") is None
    finally:
        wft.clear("s1286", "o1286")
