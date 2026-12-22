"""REAL-PATH (ORW-1300 #4587, ORW-1696): the reading's typed meeting call rides the message's own `resolvePlayerMove` into a REAL engine, which holds the meeting; the assertion is the engine's own
`getGameState.houseMeetingHeard`. The hand-off is a side channel keyed by the client message id (`note_meeting_read` -> `move:<id>`), the kind of seam a faked engine cannot test. Roles only."""
import pytest

pytestmark = pytest.mark.browser  # needs the BUILT engine (dist/main.js): runs in the fe-browser-tests lane, where a missing bundle is red, not a silent skip

import _realpath_reading as rp
from _realpath_reading import prop


@pytest.fixture(scope="module")
def base():
    yield from rp.boot_engine()


def _played(p):
    p.new_game()
    p.call("noteMessage", {"messageId": "rp-played"})  # a person is playing: only then can a meeting be held
    return p.present()


def test_a_typed_meeting_call_is_held_by_the_engine_and_the_same_words_without_it_hold_none(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "mt")
    here = _played(p)
    accused, other, listener = here[0], here[1], here[4]
    # words alone: the reading proposes no meeting, so nothing is held
    p.turn("I think the whole house should hear what she is up to", [prop("talk", [listener])])
    p.resolve_move("I think the whole house should hear what she is up to")
    assert p.call("getGameState").get("houseMeetingHeard") is None
    # the typed call: the same engine, the claim as read
    p.turn("everybody gather, she is after him", [prop("talk", [listener]), prop("meeting-call", meeting={"accused": accused, "claim": "going-after", "object": other})])
    ans = p.resolve_move("everybody gather, she is after him")
    sent = [a for a, _ in p.sent("resolvePlayerMove")][-1]
    assert sent["meeting"] == {"accused": accused, "claim": "going-after", "object": other}
    heard = p.call("getGameState")["houseMeetingHeard"]
    assert heard["claim"]["kind"] == "going-after" and heard["caller"] == "P"
    assert ans["beatsCommitted"] >= 1


def test_a_meeting_the_reading_did_not_call_on_this_message_is_never_carried_over_from_the_last(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "mn")
    here = _played(p)
    p.turn("gather round", [prop("meeting-call", meeting={})])  # a bare call: the player's own plea to the house
    p.resolve_move("gather round")
    assert "meeting" in p.sent("resolvePlayerMove")[-1][0]
    p.turn("never mind, just chatting", [prop("talk", [here[4]])])
    p.resolve_move("never mind, just chatting")
    assert "meeting" not in p.sent("resolvePlayerMove")[-1][0], "last message's meeting call must not ride this message to the engine"
