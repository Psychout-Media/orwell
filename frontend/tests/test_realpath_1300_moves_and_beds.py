"""REAL-PATH (ORW-1300 slices, ORW-1659, ORW-1666, ORW-1649/1650): the reading's move, typed search, bed claim and bed-near go through the real `reading_call.validate` -> `reading_dispose` -> `orwell_engine`
client into a REAL engine process; the assertion is the engine's own state (`whereabouts`) and answer. Roles only. Needs `npm run build`."""
import pytest

pytestmark = pytest.mark.browser  # needs the BUILT engine (dist/main.js): runs in the fe-browser-tests lane, where a missing bundle is red, not a silent skip

import _realpath_reading as rp
from _realpath_reading import prop


@pytest.fixture(scope="module")
def base():
    yield from rp.boot_engine()


def test_a_typed_move_walks_the_player_to_that_room_in_the_engine(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "mv").new_game()
    assert p.room() == "living-room"
    assert p.turn("off to the kitchen", [prop("move", room="kitchen")]) is True
    assert p.room() == "kitchen"  # the engine's own whereabouts, not the front end's say-so
    assert [a for a, _ in p.sent("moveTo")] == [{"room": "kitchen"}]


def test_a_typed_search_by_id_walks_to_the_room_the_houseguest_is_in(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "sr").new_game()
    p.call("moveTo", {"room": "kitchen"})
    wa = p.call("whereabouts")
    elsewhere = next((r for r in wa["nearby"] if r["present"]), None)
    assert elsewhere, "positive control: someone is in a neighbouring room"
    target = elsewhere["present"][0]["id"]
    assert p.turn("looking for company", [prop("search", [target])]) is True
    args, ans = p.sent("resolvePlayerMove")[0]
    assert args["search"] == {"who": target}  # the typed id, not words, is what the engine was handed
    assert target in p.present() or p.room() != "kitchen"
    assert any(h["id"] == target for h in p.call("whereabouts")["present"]), "the engine put the player in the room the houseguest is in"


def test_a_bed_claim_makes_that_bedroom_the_players_own_in_the_engine(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "bd").new_game()
    assert p.call("whereabouts").get("playerBedRoom") is None
    assert p.turn("I'll take a bed in bedroom a", [prop("claim-bed", room="bedroom-a")]) is True
    wa = p.call("whereabouts")
    assert wa.get("playerBedRoom") == "bedroom-a" and wa["room"] == "bedroom-a"
    args, ans = p.sent("resolvePlayerMove")[0]
    assert args["bed"] == {"kind": "claim", "room": "bedroom-a"} and ans["playerMove"]["to"] == "bedroom-a"


def test_a_swap_ask_and_a_bed_near_a_houseguest_reach_the_engine_as_structured_asks_and_are_answered(base, monkeypatch):
    """The engine's own boundary accepts the exact `bed` argument the front end sends (a refusal there would silently drop the ask), and answers it. In the premiere nobody else holds a bed yet, so the
    honest answer is "no change": the player keeps the bed they claimed."""
    p = rp.Player(base, monkeypatch, "bn").new_game()
    assert p.turn("I'll take a bed in bedroom a", [prop("claim-bed", room="bedroom-a")]) is True
    who = next(h for h in p.call("getGameState")["house"] if h["id"] != "player")["id"]
    for kind, ask in (("bed-near", "near"), ("swap-bed", "swap")):
        assert p.turn("put me by them", [prop(kind, [who])]) is True  # the reading owned it: no old word path runs
        args, ans = p.sent("resolvePlayerMove")[0]
        assert args["bed"] == {"kind": ask, "who": who}  # by id: the words name no one
        assert ans["playerMove"] is None and ans["beatSeq"] >= 1  # answered by the engine, not refused at the door
        assert p.call("whereabouts")["playerBedRoom"] == "bedroom-a"
