"""ORW-1297 (TC-3.9) slice 1: a week's competitions, nominations, veto and eviction advance on the game's schedule and the player's own cards, never because an end-of-turn belt pushed them.

Measured on main (8abae4dff) with the A64 week-1 walk (real engine + real front end + a stub narrator that calls NO tools): the week completes, the schedule path (the pre-resolve of a due beat, before
the narrator) walks every beat, and yet the end-of-turn backstop also committed three beats itself ("committed advanceGame silently (stall L0)": twice at the HOH competition, once at nominations). Each
time it was a SECOND beat on a turn where the pre-resolve had already walked one, committed AFTER the reply, so the narrator never told it and the next turn opened on a re-ground.

Root cause: the #670 double-advance guard. The pre-resolve marks "a beat was walked this turn" with `mark_pre_resolved_advance(user)`, which skipped a None owner (auth off), while the agent loop reads it
as `consume_pre_resolved_advance(owner or "")`. With the owner None the mark was never written, so the backstop never stood down. Fixed by keying both sides the same way (None and "" are one owner).

Prod runs with auth on (a named owner), so this exact miss does not happen there; it does on every auth-off stack (the real-loop tests, the smoke boot), which is where the schedule path is measured.
The real-loop test below is the measurement the card asks for before the narrator's advance belts are removed (slice 2): the week completes with zero belt-committed beats. Roles only.
"""
from __future__ import annotations

import os
import re

import pytest

from routes import chat_helpers as ch
from test_m0_3_midgen_join import _stack  # noqa: F401  (the shared real-stack fixture)


@pytest.fixture(autouse=True)
def _clean():
    ch._PRE_RESOLVED_ADVANCE.clear()
    yield
    ch._PRE_RESOLVED_ADVANCE.clear()


@pytest.mark.parametrize("owner", [None, ""])
def test_an_auth_off_owner_marked_by_the_pre_resolve_is_seen_by_the_end_of_turn_backstop(owner):
    """The pre-resolve walks a beat for an auth-off owner (None); the agent loop asks with `owner or ""`. It must read True once, then False (one-shot per turn). Red on main: the mark skipped None."""
    ch.mark_pre_resolved_advance(owner)
    assert ch.consume_pre_resolved_advance(None or "") is True, "the backstop must see the beat the pre-resolve walked this turn"
    assert ch.consume_pre_resolved_advance(None or "") is False, "one-shot: the next turn starts clean"


def test_a_named_owner_keeps_its_own_mark():
    ch.mark_pre_resolved_advance("p1")
    assert ch.consume_pre_resolved_advance("p2") is False, "another owner's turn is not marked"
    assert ch.consume_pre_resolved_advance("p1") is True
    assert ch.consume_pre_resolved_advance("p1") is False


_SILENT = re.compile(r"committed advanceGame silently \((?P<why>[^,]*), phase=(?P<phase>[^)]*)\)")
_FORCED_WIRE = re.compile(r"#1154 forcing tool_choice=.*'advanceGame'.* at phase=(?P<phase>\S+)")


@pytest.mark.browser
def test_a_week_completes_on_the_schedule_with_no_beat_committed_by_a_belt(_stack):  # noqa: F811
    """The A64 'player on the block' walk (stub narrator, no tools): the week reaches its eviction, and no beat was committed by the end-of-turn backstop. Red on main: 3 silent commits.

    The wire-forced advanceGame demands (#1154) and the stall nudges are still SENT on main and here (the stub ignores them); they are counted in the failure text for slice 2, not asserted."""
    from _a64_walk import NOMINEE_SEEDS, _assert_the_eviction_landed, _walk_seeded_week
    log = _stack["fe_log"]
    start = os.path.getsize(log)
    _, obs = _walk_seeded_week(_stack, NOMINEE_SEEDS, "block", "orw1297-week")
    _assert_the_eviction_landed(obs)
    with open(log, encoding="utf-8", errors="replace") as fh:
        fh.seek(start)
        text = fh.read()
    silent = [(m["why"], m["phase"]) for m in _SILENT.finditer(text)]
    forced_wire = [m["phase"] for m in _FORCED_WIRE.finditer(text)]
    assert silent == [], (f"a beat was committed by the end-of-turn backstop, after the reply, untold: {silent} "
                          f"(also measured, not asserted: {len(forced_wire)} wire-forced advanceGame demands at {sorted(set(forced_wire))})")

