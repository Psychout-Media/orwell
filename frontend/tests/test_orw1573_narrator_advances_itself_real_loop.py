"""ORW-1573 slice 2 - a narrator that runs ahead and then calls advanceGame ITSELF in the same turn, through the REAL loop: real engine (dist/main.js) + real FE chat route + a fake narrator.
Early in the champagne circle one reply voices a toast for EVERY houseguest though the engine has released only the first few, and in the same round the narrator calls `advanceGame`.
The engine must not release a houseguest the reply already showed toasting (each toasts once across the circle), and the player's own slot still comes. The opposite direction: a narrator
that voices nobody ahead and calls `advanceGame` costs no houseguest their own toast. The narrator and the reading of the shown reply are stubs. Roles only. Needs the built engine bundle."""
from __future__ import annotations

import pytest

from test_a40_due_ceremony_real_loop import _fresh
from test_m0_3_midgen_join import STUB, _stack  # noqa: F401  (the shared real-stack fixture)
from test_orw1573_overrunning_narrator_real_loop import _entrance, _line, _reader, _released
from test_p0h_day1_clock_e2e import _engine, _send, _session

pytestmark = pytest.mark.browser


def _to_the_circle(stack, tag):
    _fresh(stack, seed=41)
    sid = _session(stack, tag)
    _send(stack, sid, "Hello house.", f"{tag}-first")
    for k in range(300):  # production brings the arrivals in on game minutes (ORW-1524): the engine's own per-message tick, as the web tier sends it
        if _entrance(stack).get("stage") != "entrances":
            break
        _engine(stack, "noteMessage", {"messageId": f"{tag}-tick-{k}"})
        _engine(stack, "advanceGame")
    assert _entrance(stack).get("stage") == "toast"
    released, n = set(), 0
    while not released:
        assert n < 6, "the circle never released a first houseguest"
        n += 1
        _send(stack, sid, "Next.", f"{tag}-{n}")
        released.update(_released(_entrance(stack)))
    return sid, released


def _engine_moved(ent, before):
    """The circle moved on: a new release (a different latest speaker set) or the stage left the toasts."""
    return _released(ent) != before or ent.get("stage") != "toast"


def _play_out(stack, sid, tag, released, ahead, ent):
    n, again = 0, set()
    player_slot = ent.get("playerToast") in ("now", "done")
    for _ in range(80):
        if ent.get("stage") != "toast":
            break
        n += 1
        _send(stack, sid, "Next.", f"{tag}-after-{n}")
        ent = _entrance(stack)
        again.update(x for x in _released(ent) if x in ahead)
        released.update(_released(ent))
        player_slot = player_slot or ent.get("playerToast") in ("now", "done")
    return again, ent, player_slot


def test_a_narrator_that_runs_ahead_then_advances_itself_does_not_make_anyone_toast_twice(_stack, monkeypatch):  # noqa: F811
    monkeypatch.setattr(STUB, "toast_reader", _reader)
    sid, released = _to_the_circle(_stack, "o1573n")
    everyone = _entrance(_stack)["arrivedNames"]
    entry = {"deltas": [f'@[{name}] - "{_line(name)}."\n\n' for name in everyone], "delay": 0,
             "tool_calls": [{"name": "advanceGame", "args": {}}]}
    STUB.script.append(entry)
    before = _released(_entrance(_stack))
    body = _send(_stack, sid, "Here we go?", "o1573n-overrun")
    assert not any(e is entry for e in STUB.script), "the scripted reply with the narrator's own advanceGame was consumed by the turn"
    ent = _entrance(_stack)
    assert _engine_moved(ent, before), f"the narrator's advanceGame took effect in the engine right after the turn (not only consumed from the script): {before} -> {_released(ent)} {ent.get('stage')}"
    ahead = [name for name in everyone if _line(name) in body and name not in released]
    assert len(ahead) >= 8, f"the overrunning reply must have been shown: {len(ahead)} ahead of release in {body[:200]!r}"
    again = {x for x in _released(ent) if x in ahead}  # the narrator's own advance, in the same turn
    released.update(_released(ent))
    more, ent, player_slot = _play_out(_stack, sid, "o1573n", released, ahead, ent)
    again |= more
    assert not again, f"released again after the player had already been shown their toast: {sorted(again)}"
    assert ent.get("stage") == "done" and player_slot, f"the circle closes and the player keeps their slot: {ent.get('stage')} {player_slot}"


def test_a_narrator_that_advances_without_running_ahead_costs_no_houseguest_their_toast(_stack, monkeypatch):  # noqa: F811
    monkeypatch.setattr(STUB, "toast_reader", _reader)
    sid, released = _to_the_circle(_stack, "o1573g")
    entry = {"deltas": ["The glasses go round and the circle waits for the next toast.\n\n"], "delay": 0,
             "tool_calls": [{"name": "advanceGame", "args": {}}]}
    STUB.script.append(entry)
    before = _released(_entrance(_stack))
    _send(_stack, sid, "Here we go?", "o1573g-advance")
    assert not any(e is entry for e in STUB.script), "the scripted reply with the narrator's own advanceGame was consumed by the turn"
    ent = _entrance(_stack)
    assert _engine_moved(ent, before), f"the narrator's advanceGame took effect in the engine right after the turn (not only consumed from the script): {before} -> {_released(ent)} {ent.get('stage')}"
    released.update(_released(ent))
    everyone = set(ent["arrivedNames"])
    _again, ent, player_slot = _play_out(_stack, sid, "o1573g", released, set(), ent)
    assert ent.get("stage") == "done" and player_slot, f"the circle closes and the player keeps their slot: {ent.get('stage')} {player_slot}"
    assert everyone <= released, f"every houseguest is released for their own toast: missing {sorted(everyone - released)}"
