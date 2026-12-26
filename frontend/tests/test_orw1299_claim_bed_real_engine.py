"""ORW-1299 REAL PATH: a real engine process, the reading OFF (the turn is not read), the stubbed narration claims a bed / a room the engine never gave; the one check (its default reader, the real FE engine
client) yields a finding and a rewrite whose input names the real state; and once the engine really holds the bed (or the player really is in the room) the same draft is no finding. Roles only. Needs the
built engine bundle (`npm run build`)."""
import asyncio

import pytest

pytestmark = pytest.mark.browser  # needs the BUILT engine (dist/main.js): runs in the lane that builds it

import _realpath_reading as rp  # noqa: E402

BED = "You claim the single bed by the window. Someone frowns."


@pytest.fixture(scope="module")
def base():
    yield from rp.boot_engine()


def _turn(p, draft, monkeypatch):
    """The held draft through `one_check_turn._check_turn` as a turn runs it (no reading, no commit hook): returns (verdict, the messages the rewrite was asked with)."""
    from src import engine_read_cache, one_check, one_check_turn
    monkeypatch.setenv("ORWELL_READING_CALL", "0")
    monkeypatch.setattr(one_check, "go_live_rules", lambda: ("predisplay-bed-claim", "predisplay-room-claim"))
    engine_read_cache.clear()
    one_check.reset_registry()
    asked = []

    async def rewrite(msgs):
        asked.append(msgs)
        return "The beds stand as they were; nobody has taken one."

    try:
        v = asyncio.run(one_check_turn._check_turn(p.user, draft, messages=[{"role": "system", "content": "sys"}, {"role": "user", "content": "I look around."}], rewrite=rewrite))
    finally:
        one_check.reset_registry()
        engine_read_cache.clear()
    return v, asked


def test_a_bed_the_engine_does_not_hold_is_a_finding_and_the_rewrite_names_the_real_state(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "cb").new_game()
    assert p.call("whereabouts").get("playerBedRoom") is None
    v, asked = _turn(p, BED, monkeypatch)
    assert v.result == "rewritten" and "predisplay-bed-claim" in v.rules, v
    note = str(asked[0][-1]["content"])
    assert "does not hold a bed" in note and "ask for one again" in note
    assert p.call("whereabouts").get("playerBedRoom") is None, "the check never writes the game"


def test_a_bed_the_engine_really_holds_is_no_finding(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "cp").new_game()
    assert p.turn("I'll take a bed in bedroom a", [rp.prop("claim-bed", room="bedroom-a")]) is True  # the reading's own claim committed earlier in the turn
    assert p.call("whereabouts").get("playerBedRoom") == "bedroom-a"
    v, asked = _turn(p, BED, monkeypatch)
    assert v.result == "pass" and asked == [], v


def test_a_room_the_engine_never_walked_the_player_to_is_a_finding_naming_the_real_room(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "cr").new_game()
    here = p.room()
    assert here != "kitchen"
    v, asked = _turn(p, "You walk into the kitchen and lean on the counter.", monkeypatch)
    assert v.result == "rewritten" and "predisplay-room-claim" in v.rules, v
    assert "the player is in " in str(asked[0][-1]["content"])
    p.call("moveTo", {"room": "kitchen"})
    v, asked = _turn(p, "You walk into the kitchen and lean on the counter.", monkeypatch)
    assert v.result == "pass" and asked == [], v
