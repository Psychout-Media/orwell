"""ORW-1299: a narrated bed the engine does not hold for the player, and a room move the engine never made, are findings of the one check (kinds `bed-claim` / `room-claim`), corrected from the engine's
own state. Backed claims (the engine holds the bed, the player is in that room, or the turn's own claimBed committed) are not findings. Roles only."""
import asyncio

import pytest

from src import claim_commit, one_check as oc
from src.one_check_rules import predisplay as pdr

pytestmark = pytest.mark.usefixtures("converted_rules_promoted")

BED_DRAFT = "You claim the single bed by the window. Rowan frowns."
MOVE_DRAFT = "You walk into the kitchen and lean on the counter."


def _wh(**kw):
    wh = {"room": "bedroom-a", "roomNames": {"bedroom-a": "the Blue Bedroom", "kitchen": "the Kitchen", "bedroom-b": "the Red Bedroom"}, "present": [],
          "bedLayout": {"singles": 2, "doubles": 0}, "beds": [{"name": "the bed by the window"}, {"name": "the bed by the door"}]}
    wh.update(kw)
    return {"timeOfDay": "night", "asleep": [], "whereabouts": wh, "beatSeq": 3}


def _run(text, state, owner="o1299"):
    oc.reset_registry()
    pdr.register()
    ctx = oc.CheckContext(owner, "game", lambda o: state)
    res = asyncio.run(oc.run_check(ctx, text))
    return res, [f for f in res.findings if f.fact_kind in ("bed-claim", "room-claim")]


@pytest.fixture(autouse=True)
def _clean():
    oc.reset_registry()
    yield
    oc.reset_registry()


def test_the_kinds_are_mapped_and_covered():
    assert pdr.KIND["claim-bed"] == "bed-claim" and pdr.KIND["player-room"] == "room-claim"
    assert {"bed-claim", "room-claim"} <= set(pdr.KINDS)


def test_an_unbacked_bed_claim_is_a_finding_naming_the_real_beds():
    res, fs = _run(BED_DRAFT, _wh())
    assert len(fs) == 1 and fs[0].rule == "predisplay-bed-claim" and "bed by the window" in fs[0].sentence
    c = fs[0].correction
    assert "does not hold a bed" in c and "the player can ask for one again" in c and "the bed by the door" in c


def test_a_bed_the_engine_holds_is_not_a_finding():
    assert _run(BED_DRAFT, _wh(playerBed=True, playerBedRoom="bedroom-a"))[1] == []


def test_a_bed_the_turns_own_claimbed_committed_is_not_a_finding(monkeypatch):
    owner = "o1299-committed"
    monkeypatch.setattr(claim_commit, "committed", lambda o, tools: o == owner and "claimBed" in tools)
    assert _run(BED_DRAFT, _wh(), owner)[1] == []


def test_an_unbacked_room_move_is_a_finding_naming_the_real_room():
    res, fs = _run(MOVE_DRAFT, _wh())
    assert len(fs) == 1 and fs[0].rule == "predisplay-room-claim"
    assert fs[0].engine_fact == {"player_room": "the Blue Bedroom"}
    assert "the player is in the Blue Bedroom" in fs[0].correction and "ask to move again" in fs[0].correction


def test_a_move_into_the_room_the_player_is_really_in_is_not_a_finding():
    assert _run(MOVE_DRAFT, _wh(room="kitchen"))[1] == []


def test_the_correction_holds_no_number_and_only_closed_names():
    _res, fs = _run(BED_DRAFT, _wh(playerBedRoom=None))
    assert not any(ch.isdigit() for ch in fs[0].correction)
    assert set(fs[0].engine_fact) <= set(oc.WHITELIST["bed-claim"])


def test_the_unbacked_claim_kinds_are_live_in_the_shipped_default_and_the_old_default_migrates():
    """ORW-1299 (Coordinator: built means on): option B is only in effect if the two kinds act by default; the version moved so an untouched install gets them and a hand-edited list stands."""
    import src.settings as st
    d = st.DEFAULT_SETTINGS["game_one_check_go_live_rules"]
    assert "predisplay-bed-claim" in d and "predisplay-room-claim" in d
    assert st.DEFAULT_SETTINGS["game_one_check_go_live_rules_version"] == 6
    outgoing = [r for r in d if r not in ("predisplay-bed-claim", "predisplay-room-claim")]
    assert set(outgoing) in [set(x) for x in st._PRIOR_GO_LIVE_DEFAULTS]
    up = st._migrate_go_live_rules({"game_one_check_go_live_rules": outgoing, "game_one_check_go_live_rules_version": 5})
    assert set(up["game_one_check_go_live_rules"]) == set(d)
    hand = st._migrate_go_live_rules({"game_one_check_go_live_rules": ["fact-judge"], "game_one_check_go_live_rules_version": 5})
    assert hand["game_one_check_go_live_rules"] == ["fact-judge"]
