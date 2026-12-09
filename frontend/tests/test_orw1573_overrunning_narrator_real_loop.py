"""ORW-1573 - the 11-28 shape through the REAL loop: real engine (dist/main.js) + real FE chat route + a fake narrator that OVERRUNS. Early in the champagne circle one reply voices a toast for EVERY
houseguest, though the engine has released only the first few. The player keeps going until the circle closes: no houseguest the reply showed toasting may be released afterwards (each toasts once), and
the player's own slot still comes. The narrator and the reading of the shown reply are stubs. Roles only. Needs the built engine bundle (skips cleanly without it)."""
from __future__ import annotations

import pytest

from test_a40_due_ceremony_real_loop import _fresh
from test_m0_3_midgen_join import STUB, _stack  # noqa: F401  (the shared real-stack fixture)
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


def test_a_reply_that_runs_ahead_of_the_circle_does_not_make_anyone_toast_twice(_stack, monkeypatch):  # noqa: F811
    monkeypatch.setattr(STUB, "toast_reader", _reader)
    _fresh(_stack, seed=41)
    sid = _session(_stack, "orw1573")
    _send(_stack, sid, "Hello house.", "o1573-first")
    for k in range(300):  # production brings the arrivals in on game minutes (ORW-1524): the engine's own per-message tick, as the web tier sends it
        if _entrance(_stack).get("stage") != "entrances":
            break
        _engine(_stack, "noteMessage", {"messageId": f"o1573-tick-{k}"})
        _engine(_stack, "advanceGame")
    assert _entrance(_stack).get("stage") == "toast"
    released, n = set(), 0

    def turn(text):
        nonlocal n
        n += 1
        body = _send(_stack, sid, text, f"o1573-{n}")
        ent = _entrance(_stack)
        released.update(_released(ent))
        return body, ent

    while not released:
        assert n < 6, "the circle never released a first houseguest"
        turn("Next.")
    everyone = _entrance(_stack)["arrivedNames"]
    STUB.script.append({"deltas": [f'@[{name}] - "{_line(name)}."\n\n' for name in everyone], "delay": 0})
    body, ent = turn("Here we go?")
    voiced = [name for name in everyone if _line(name) in body]
    ahead = [name for name in voiced if name not in released]
    assert len(ahead) >= 8, f"the overrunning reply must have been shown: {len(voiced)} voiced, {len(ahead)} ahead of release"

    again, player_slot = set(), ent.get("playerToast") in ("now", "done")
    for _ in range(80):
        if ent.get("stage") != "toast":
            break
        body, ent = turn("Next.")
        again.update(x for x in _released(ent) if x in ahead)
        player_slot = player_slot or ent.get("playerToast") in ("now", "done")
    assert not again, f"released again after the player had already been shown their toast: {sorted(again)}"
    assert ent.get("stage") == "done" and player_slot, f"the circle closes and the player keeps their slot: {ent.get('stage')} {player_slot}"
