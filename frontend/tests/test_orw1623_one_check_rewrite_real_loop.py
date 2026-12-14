"""ORW-1623 (for ORW-1616) - the one check REWRITES a reply, through the REAL loop: real engine (dist/main.js) + real FE chat route + a fake narrator whose draft the one check sends back for a rewrite.
The draft opens with a line that speaks for the player (a go-live rule of the one check), voices one houseguest's champagne toast ahead of the circle's release, and the narrator calls `advanceGame` in the same
round, so the reading of the DRAFT holds that houseguest back. The rewrite (a scripted answer to the check's rewrite call) leaves the toast out. The reply the player was shown does not hold it, so the
houseguest is let go: the engine does not count them as having toasted, and they are released later and toast once. A rewrite that keeps the toast is the guard: the houseguest stays recorded and is never
released. The narrator, the rewrite and the reading of the shown reply are stubs. Roles only. Needs the built engine bundle."""
from __future__ import annotations

import pytest

from test_a40_due_ceremony_real_loop import _fresh
from test_m0_3_midgen_join import STUB, _fresh_stub_script, _set_one_check, _stack  # noqa: F401  (the shared real-stack fixtures: the stack, and the empty scripted queues each test starts with)
from test_orw1573_overrunning_narrator_real_loop import _entrance, _line, _reader, _released
from test_p0h_day1_clock_e2e import _engine, _send, _session

pytestmark = pytest.mark.browser

OPENER = "You tell the whole house you hate every one of them."  # the reply speaks for the player: a go-live rule of the one check (player-voice) sends it back for a rewrite


def _circle(stack, tag, monkeypatch):
    from src import orwell_toasts_shown as ts
    monkeypatch.setattr(STUB, "toast_reader", _reader)
    _fresh(stack, seed=41)
    _set_one_check(stack, True)
    sid = _session(stack, tag)
    _send(stack, sid, "Hello house.", f"{tag}-first")
    for k in range(300):  # production brings the arrivals in on game minutes (ORW-1524)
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


def _toasts_after(stack, sid, tag, who, released):
    """Play the circle out; how many times `who` is released after this point."""
    times, ent = 0, _entrance(stack)
    last = _released(ent)  # the entrance view keeps the latest release until the next one: count a houseguest only when a NEW release names them
    for n in range(80):
        if ent.get("stage") != "toast":
            break
        _send(stack, sid, "Next.", f"{tag}-after-{n}")
        ent = _entrance(stack)
        now = _released(ent)
        if now != last:
            times += sum(1 for x in now if x == who)
            last = now
        released.update(_released(ent))
    return times, ent


def _drive(stack, tag, monkeypatch, rewrite):
    sid, released = _circle(stack, tag, monkeypatch)
    ent = _entrance(stack)
    ahead = [name for name in ent["arrivedNames"] if name not in released]
    who = ahead[0]
    draft = f'{OPENER}\n\nThe {tag} night goes on.\n\n@[{who}] - "{_line(who)}."\n\n'  # distinct per test: the FE keeps the last reply per game (a repeat of it is dropped before the check), and both tests share one FE
    STUB.script.append({"deltas": [draft], "delay": 0, "tool_calls": [{"name": "advanceGame", "args": {}}]})
    STUB.rewrite_script.append(rewrite(who))
    body = _send(stack, sid, "Here we go?", f"{tag}-draft")
    assert not STUB.rewrite_script, "the one check asked for the rewrite (the scripted rewrite was consumed)"
    assert OPENER not in body, "the player was shown the rewrite, not the draft"
    return sid, released, who, body


def test_a_rewrite_that_drops_the_toast_lets_the_houseguest_go_and_they_toast_once_later(_stack, monkeypatch):  # noqa: F811
    sid, released, who, body = _drive(_stack, "o1623a", monkeypatch, lambda who: "The glasses go round and the circle waits for the next toast.")
    assert _line(who) not in body, "the shown reply does not hold the toast"
    assert _entrance(_stack).get("draftHeld") in (None, 0), "nothing is held back any more"
    already = who in released | set(_released(_entrance(_stack)))  # the narrator's own advance may have released others, never the one a draft held
    assert not already or who not in _released(_entrance(_stack)), "the houseguest was not released while held"
    times, ent = _toasts_after(_stack, sid, "o1623a", who, released)
    assert ent.get("stage") == "done"
    assert times == 1, f"let go, so released once at their own turn: {times}"


def test_a_rewrite_that_keeps_the_toast_keeps_the_houseguest_recorded_and_they_are_never_released(_stack, monkeypatch):  # noqa: F811
    sid, released, who, body = _drive(_stack, "o1623b", monkeypatch, lambda who: f'@[{who}] - "{_line(who)}."\n\n')
    assert _line(who) in body, "the shown reply keeps the toast"
    times, ent = _toasts_after(_stack, sid, "o1623b", who, released)
    assert ent.get("stage") == "done"
    assert times == 0, f"shown ahead, so never released: {times}"
