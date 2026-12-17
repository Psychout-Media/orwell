"""ORW-771 / ORW-790: the vote beat for a player ON THE BLOCK, through the REAL stack. Real engine (dist/main.js) + real FE routes + a scripted fake narrator; the seeded season whose NPC HOH puts the
player on the block (the same walk as test_orw816). The walk stops where the eviction ceremony opens; the test presses Continue through the FE's own route (the press the card sends), one step at a time,
and when a press carries the engine's sealed vote beat it sends the hidden cue as a real chat turn. Checked: a press that carries the sealed vote beat says so (`voteBeatCue`, and at least one press of the ceremony does); the cue turn is a beat
turn (the ceremony does not move, no clock is charged),. No state is set by hand. Roles only. Needs the built engine bundle."""
from __future__ import annotations

import json
import pathlib
import re

import pytest

from test_m0_3_midgen_join import _stack, _post_json  # noqa: F401  (the shared real-stack fixture)
from test_p0h_day1_clock_e2e import _schedule, _engine, _send
from _a64_walk import NOMINEE_SEEDS, _walk_seeded_week, _roles
from _walk_snapshot import at_walked_state

pytestmark = pytest.mark.browser

_JS = (pathlib.Path(__file__).resolve().parent.parent / "static" / "js" / "orwellDecision.js").read_text()
CUE = json.loads('"' + re.search(r'const VOTE_BEAT_CUE = "(.*)";', _JS).group(1) + '"')


def _read(stack):
    _, st = _schedule(stack)
    ev = st.get("eviction") or {}
    return st, {"pending": (st.get("pending") or {}).get("kind"), "revealed": len(ev.get("votesRevealed") or []), "roles": _roles(st),
                "minutes": (_schedule(stack)[0] or {}).get("minutesUntil")}


def _at_the_eviction_ceremony(stack):
    """ORW-414: the week walks once per module (to where the eviction ceremony opens, the player on the block); each test gets the engine back in exactly that state."""
    return at_walked_state(stack, "orw790-eviction-ceremony", lambda s: _walk_seeded_week(s, NOMINEE_SEEDS, "block", "orw790", stop_at_eviction_ceremony=True, quick_day1=True)[0],
                           lambda s: _read(s)[1])


def test_a_press_that_carries_the_vote_beat_arms_the_cue_and_the_cue_turn_does_not_move_the_ceremony(_stack):  # noqa: F811
    sid = _at_the_eviction_ceremony(_stack)
    st, now = _read(_stack)
    assert now["pending"] == "ceremony-step" and now["roles"]["cer"] == "eviction", f"the walk did not stop at the eviction ceremony: {now}"
    assert now["roles"]["me"] in now["roles"]["nominees"], f"the player is not on the block: {now}"
    armed = []
    for press in range(40):
        if now["roles"]["out"]:
            break
        res = _post_json(_stack["fe"], "/api/orwell/ceremony-continue", {}, timeout=120)
        _, now = _read(_stack)
        if res.get("voteBeatCue"):
            armed.append(press)
            before = dict(now)
            _send(_stack, sid, CUE, f"orw790-cue-{press}")
            _, after = _read(_stack)
            assert after["revealed"] == before["revealed"] and after["pending"] == before["pending"] and after["roles"]["out"] == before["roles"]["out"], \
                f"the cue turn moved the ceremony: {before} -> {after}"
            assert after["minutes"] == before["minutes"], f"the cue turn charged the clock: {before['minutes']} -> {after['minutes']}"
    print("ORW790 presses that armed the cue:", armed)
    assert now["roles"]["out"], f"Continue never reached the result: {now}"
    assert armed, "no press of a played eviction vote carried the sealed vote beat (voteBeatCue never set)"


PLEAS = [
    "Please keep me. I have been loyal to every one of you, and I never turned on anyone in this house.",
    "Listen, whatever you were told about me, ask me first. I would never put any of you up. That's all I have to say.",
    "I'm done talking, I trust you to do the right thing.",
]


def test_a_plea_typed_during_the_eviction_ceremony_never_moves_it(_stack):  # noqa: F811
    """ORW-790 / ORW-738 (the plea turn at 01:23: the FE's forced stall advance during the ceremony ate the plea reply and the next turn jumped about 20 beats). With a narrator that calls NO tools, every typed plea
    during an open eviction ceremony - closing remarks like "That's all" and "I'm done" included - must leave the ceremony exactly where it was: no ballot read, no result, the same open card. The ceremony
    moves on the player's own Continue press only."""
    sid = _at_the_eviction_ceremony(_stack)
    _, now = _read(_stack)
    assert now["pending"] == "ceremony-step" and now["roles"]["cer"] == "eviction" and not now["roles"]["out"], f"the walk did not stop at the open eviction ceremony: {now}"
    for i, plea in enumerate(PLEAS):
        before = _read(_stack)[1]
        _send(_stack, sid, plea, f"orw790-plea-{i}")
        after = _read(_stack)[1]
        for k in ("pending", "revealed"):
            assert after[k] == before[k], f"plea {i} moved the ceremony ({k}): {before} -> {after}"
        assert after["roles"]["out"] == before["roles"]["out"], f"plea {i} ended the eviction: {before} -> {after}"
