"""REAL-PATH (ORW-1069 slice 3 #4545, ORW-1686, ORW-1300 voiced/in-return, ORW-899 #4531): the player's promise and deal pitch, as the stubbed model reads them, through the real validator and disposer
into a REAL engine. What counts as the player's own promise is the engine's record (`disposePromise` answer) and what counts as an offer is the engine's deal list. Roles only."""
import pytest

pytestmark = pytest.mark.browser  # needs the BUILT engine (dist/main.js): runs in the fe-browser-tests lane, where a missing bundle is red, not a silent skip

import _realpath_reading as rp
from _realpath_reading import prop


@pytest.fixture(scope="module")
def base():
    yield from rp.boot_engine()


def test_a_pledge_is_recorded_by_the_engine_as_the_players_own_promise_to_that_houseguest(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "pl").new_game()
    to = p.present()[2]
    p.turn("I will not put you up", [prop("promise", [to], promise={"what": "no-nominate", "voiced": "pledge"})])
    args, ans = p.sent("disposePromise")[0]
    assert args["what"] == "no-nominate" and args["to"] == [to]
    assert ans["outcome"] == "recorded" and ans["to"] == [to] and ans["heardBy"]  # the room that heard it is the engine's call


def test_a_view_a_keep_quiet_pledge_and_an_in_return_offer_are_never_recorded_as_a_promise(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "nv").new_game()
    to = p.present()[2]
    p.turn("she would never put you up, I think", [prop("promise", [to], promise={"what": "no-nominate", "voiced": "view"})])
    assert p.sent("disposePromise") == []
    p.turn("my lips are sealed", [prop("promise", [to], promise={"what": "keep-quiet"})])
    assert p.sent("disposePromise") == []
    p.turn("I will not nominate you if you will not nominate me", [prop("promise", [to], promise={"what": "no-nominate", "voiced": "in-return"})])
    assert p.sent("disposePromise") == [], "a promise that waits on the other's answer is an offer, not a record"
    assert not p.call("getGameState").get("deals") or all(d["status"] != "kept" for d in p.call("getGameState")["deals"])


def test_a_pitch_the_reading_calls_a_deal_becomes_one_open_deal_in_the_engine(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "dl").new_game()
    to = p.present()[3]
    assert p.turn("you and me, safe this week?", [prop("pitch", [to], dealKind="safety", awaitsYes=True)]) is True
    args, ans = p.sent("makeDeal")[0]
    assert args["with"] == to and args["kind"] == "safety"
    deals = p.call("getGameState")["deals"]
    assert [(d["kind"], d["status"], sorted(x["id"] for x in d["parties"])) for d in deals] == [("safety", "open", sorted(["player", to]))]


def test_a_pitch_that_does_not_wait_for_a_yes_makes_no_deal(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "nd").new_game()
    p.turn("one day I might ask you for safety", [prop("pitch", [p.present()[3]], dealKind="safety", awaitsYes=False)])
    assert p.sent("makeDeal") == [] and not p.call("getGameState")["deals"]
