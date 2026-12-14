"""ORW-1573 slice 1 - a STOPPED reply through the REAL loop: real engine (dist/main.js) + real FE chat route + a fake narrator that overruns. The player streams replies as they are
written (the owner's "hold until checked" setting off), and early in the champagne circle one reply voices a toast for EVERY houseguest though the engine has released only the first
few. The player presses Stop while that reply is still coming: what was streamed stays on screen and is saved as the stopped reply. The player keeps going until the circle closes: no
houseguest the stopped reply showed toasting may be released afterwards (each toasts once), and the player's own slot still comes. With the hold ON nothing of a stopped reply is shown,
so nothing of it may be recorded either (no houseguest loses their own toast to a reply the player never saw). The narrator and the reading of the shown reply are stubs. Roles only.
Needs the built engine bundle (skips cleanly without it)."""
from __future__ import annotations

import json
import threading
import time
import urllib.request

import pytest

from _ws_turn_driver import ws_turn
from test_a40_due_ceremony_real_loop import _fresh
from test_m0_3_midgen_join import STUB, _post_json, _set_hold, _stack  # noqa: F401  (the shared real-stack fixture)
from test_p0h_day1_clock_e2e import _engine, _send, _session

pytestmark = pytest.mark.browser


def _entrance(stack):
    return (_engine(stack, "premiereIntros") or {}).get("entrance") or {}


def _released(ent):
    """The houseguests in the latest release (never the host or the player)."""
    return [x["name"] for x in ent.get("speakers") or [] if not x.get("host") and not x.get("isPlayer")]


def _line(name):
    return f"Cheers from {name} to the whole house"


def _reader(prompt):
    people, passage = prompt.split("\n\nPassage:\n", 1)
    return [{"name": n, "words": _line(n)} for n in people.removeprefix("People: ").split("; ") if _line(n) in passage]


def _canon(stack):
    return json.loads(urllib.request.urlopen(stack["fe"] + "/api/orwell/game-session", timeout=10).read()).get("sessionId") or ""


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
    return sid


def _stopped_overrun(stack, sid, tag, released, held=False):
    """One turn whose reply voices the whole circle, stopped by the player while the reply is still open. Returns (what the turn streamed to the player, the names voiced ahead)."""
    everyone = _entrance(stack)["arrivedNames"]
    gate = threading.Event()
    entry = {"deltas": [f'@[{name}] - "{_line(name)}."\n\n' for name in everyone], "delay": 0, "gate": gate}
    STUB.script.append(entry)
    out: dict = {}

    def run():
        try:
            ws_turn(stack["fe"], sid, "Here we go?", timeout=120, client_msg_id=f"{tag}-stop", live=out)
        except Exception as e:  # the assertion below names it
            out["error"] = f"{type(e).__name__}: {e}"
    t = threading.Thread(target=run, daemon=True)
    t.start()
    try:
        deadline = time.time() + 60
        while time.time() < deadline and any(e is entry for e in STUB.script):  # the narrator has the turn (its deltas are written before the gate)
            time.sleep(0.1)
        assert not any(e is entry for e in STUB.script), "the overrunning turn never reached the narrator"
        if held:
            time.sleep(1.5)  # held: nothing reaches the client to wait on; the deltas are written before the gate, so this lets the narrator's side finish
        else:
            last = _line(everyone[-1])
            while time.time() < deadline and last not in (out.get("text") or ""):  # the client has received the streamed deltas (not a fixed wait)
                time.sleep(0.1)
            assert last in (out.get("text") or ""), "the streamed deltas never reached the client"
        canon = _canon(stack)
        stopped = False
        while time.time() < deadline and not stopped:
            stopped = _post_json(stack["fe"], f"/api/chat/stop/{canon}", {}).get("stopped") is True
            if not stopped:
                time.sleep(0.2)
        assert stopped, "the open reply was not stoppable"
    finally:  # a failed assertion above must not leave the narrator parked on its gate with the turn thread running into the next test
        gate.set()
        t.join(timeout=90)
    assert not t.is_alive(), "the stopped turn never finished"
    assert "error" not in out, out.get("error")
    shown = out.get("text") or ""
    return shown, [name for name in everyone if _line(name) in shown and name not in released]


def _play_out(stack, sid, tag, released, ahead, counts=None):
    """Play the circle out. `counts` (optional) is a Counter of how many times each houseguest is released from here on: a release is counted once, when the engine's latest release CHANGES to name them."""
    n, again, ent = 0, set(), _entrance(stack)
    last = _released(ent)
    player_slot = ent.get("playerToast") in ("now", "done")
    for _ in range(80):
        if ent.get("stage") != "toast":
            break
        n += 1
        _send(stack, sid, "Next.", f"{tag}-after-{n}")
        ent = _entrance(stack)
        again.update(x for x in _released(ent) if x in ahead)
        now = _released(ent)
        if counts is not None and now != last:
            counts.update(now)
        last = now
        released.update(_released(ent))
        player_slot = player_slot or ent.get("playerToast") in ("now", "done")
    return again, ent, player_slot


def _first_release(stack, sid, tag):
    released, n = set(), 0
    while not released:
        assert n < 6, "the circle never released a first houseguest"
        n += 1
        _send(stack, sid, "Next.", f"{tag}-{n}")
        released.update(_released(_entrance(stack)))
    return released


def test_a_stopped_reply_that_ran_ahead_of_the_circle_does_not_make_anyone_toast_twice(_stack, monkeypatch):  # noqa: F811
    monkeypatch.setattr(STUB, "toast_reader", _reader)
    _set_hold(_stack, False)
    try:
        sid = _to_the_circle(_stack, "o1573s")
        released = _first_release(_stack, sid, "o1573s")
        shown, ahead = _stopped_overrun(_stack, sid, "o1573s", released)
        assert len(ahead) >= 8, f"the stopped reply must have been streamed to the player: {len(ahead)} ahead of release in {shown[:200]!r}"
        again, ent, player_slot = _play_out(_stack, sid, "o1573s", released, ahead)
        assert not again, f"released again after the player had already been shown their toast in a stopped reply: {sorted(again)}"
        assert ent.get("stage") == "done" and player_slot, f"the circle closes and the player keeps their slot: {ent.get('stage')} {player_slot}"
    finally:
        _set_hold(_stack, True)


def test_a_stopped_reply_the_player_never_saw_costs_no_houseguest_their_toast(_stack, monkeypatch):  # noqa: F811
    monkeypatch.setattr(STUB, "toast_reader", _reader)
    _set_hold(_stack, True)
    sid = _to_the_circle(_stack, "o1573h")
    released = _first_release(_stack, sid, "o1573h")
    shown, _ahead = _stopped_overrun(_stack, sid, "o1573h", released, held=True)
    assert "Cheers from" not in shown, f"a held reply that was stopped is never shown: {shown[:200]!r}"
    everyone = set(_entrance(_stack)["arrivedNames"])
    before = set(released)  # released before the stopped reply: each of them already toasted once
    from collections import Counter
    counts: Counter = Counter()
    _again, ent, player_slot = _play_out(_stack, sid, "o1573h", released, set(), counts)
    assert ent.get("stage") == "done" and player_slot, f"the circle closes and the player keeps their slot: {ent.get('stage')} {player_slot}"
    assert everyone <= released, f"every houseguest is released for their own toast (none skipped by a reply nobody saw): missing {sorted(everyone - released)}"
    assert all(counts[name] == 1 for name in everyone - before), f"each houseguest the stopped reply did not show is released exactly once: {dict(counts)}"
    assert not any(counts[name] for name in before), f"nobody released before the stopped reply is released again: {dict(counts)}"
