"""ORW-1617 - a toast reading that FAILS, through the REAL loop: real engine (dist/main.js) + real FE chat route + a fake narrator that overruns. Early in the champagne circle one reply voices a toast for
every houseguest though the engine has released only the first few; the reading of that shown reply fails (the stub utility model errors). The shown text is kept and read again at the start of the next
message, before that message steps the engine, so the toast is recorded late and nobody the player was shown is released again (each toasts once). A reading that keeps failing stops at the cap with
no loop, and the circle runs as it did before. The narrator and the reading are stubs. Roles only. Needs the built engine bundle."""
from __future__ import annotations

import pytest

from test_a40_due_ceremony_real_loop import _fresh
from test_m0_3_midgen_join import STUB, _fresh_stub_script, _stack  # noqa: F401  (the shared real-stack fixtures: the stack, and the empty scripted queues each test starts with)
from test_orw1573_overrunning_narrator_real_loop import _entrance, _line, _reader, _released
from test_p0h_day1_clock_e2e import _engine, _send, _session

pytestmark = pytest.mark.browser


def _circle_with_an_overrun(stack, tag, reader, monkeypatch):
    _fresh(stack, seed=41)
    sid = _session(stack, tag)
    _send(stack, sid, "Hello house.", f"{tag}-first")
    for k in range(300):  # production brings the arrivals in on game minutes (ORW-1524)
        if _entrance(stack).get("stage") != "entrances":
            break
        _engine(stack, "noteMessage", {"messageId": f"{tag}-tick-{k}"})
        _engine(stack, "advanceGame")
    assert _entrance(stack).get("stage") == "toast"
    monkeypatch.setattr(STUB, "toast_reader", lambda prompt: _reader(prompt))  # the reading works until the overrun (set through monkeypatch: the stub is module-global)
    released, n = set(), 0
    while not released:
        assert n < 6, "the circle never released a first houseguest"
        n += 1
        _send(stack, sid, "Next.", f"{tag}-{n}")
        released.update(_released(_entrance(stack)))
    everyone = _entrance(stack)["arrivedNames"]
    # the stack (and its read-once marker) outlives a test: a tag in the reply keeps this test's reply from reading as one an earlier test already had read
    STUB.script.append({"deltas": [f"{tag}.\n\n"] + [f'@[{name}] - "{_line(name)}."\n\n' for name in everyone], "delay": 0})
    monkeypatch.setattr(STUB, "toast_reader", reader)  # from here on the reading is the one under test
    body = _send(stack, sid, "Here we go?", f"{tag}-overrun")
    assert not STUB.script, "the scripted overrun reply was consumed by this turn"
    ent = _entrance(stack)
    released.update(_released(ent))
    ahead = [name for name in everyone if _line(name) in body and name not in released]
    return sid, released, ahead, ent


def _play_out(stack, sid, tag, released, ahead, ent):
    again, n = set(), 0
    for _ in range(80):
        if ent.get("stage") != "toast":
            break
        n += 1
        _send(stack, sid, "Next.", f"{tag}-after-{n}")
        ent = _entrance(stack)
        again.update(x for x in _released(ent) if x in ahead)
        released.update(_released(ent))
    return again, ent


def test_a_failed_reading_is_read_again_at_the_next_message_so_nobody_toasts_twice(_stack, monkeypatch):  # noqa: F811
    state = {"fail": 2}  # the end-of-turn reading and its draft cousin both fail; the retry at the next message works

    def flaky(prompt):
        if state["fail"] > 0:
            state["fail"] -= 1
            raise RuntimeError("the utility model is down")
        return _reader(prompt)

    sid, released, ahead, ent = _circle_with_an_overrun(_stack, "o1617a", flaky, monkeypatch)
    assert len(ahead) >= 8, f"the overrunning reply must have been shown: {len(ahead)} ahead of release"
    again, ent = _play_out(_stack, sid, "o1617a", released, ahead, ent)
    assert not again, f"released again after the player had been shown their toast: {sorted(again)}"
    assert ent.get("stage") == "done", f"the circle closes: {ent.get('stage')}"


def test_a_reading_that_keeps_failing_stops_at_the_cap_and_the_circle_runs_as_before(_stack, monkeypatch):  # noqa: F811
    calls = {"n": 0}

    def down(prompt):
        calls["n"] += 1
        raise RuntimeError("the utility model is down")

    sid, released, ahead, ent = _circle_with_an_overrun(_stack, "o1617b", down, monkeypatch)
    assert len(ahead) >= 8, f"the overrunning reply must have been shown: {len(ahead)} ahead of release"
    again, ent = _play_out(_stack, sid, "o1617b", released, ahead, ent)
    assert ent.get("stage") == "done", f"the circle still closes with no recording: {ent.get('stage')}"
    assert calls["n"] >= 1, "the reading was attempted"
    # one try at the end of the turn (the draft hook may add one), then at most MAX_RETRIES at the start of the next messages, and no more however long the circle runs
    assert calls["n"] <= 1 + 1 + 2, f"the retries are capped, no loop: {calls['n']} readings"
