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

import asyncio
import json
import os
import re

import pytest

from routes import chat_helpers as ch
from src import orwell_engine as oe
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


def _run(c):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(c)
    finally:
        loop.close()
        asyncio.set_event_loop(asyncio.new_event_loop())


_BALLOT = {"kind": "ceremony-step", "prompt": "A ballot is read", "options": [], "binding": False, "ceremony": {"kind": "eviction", "step": 3, "of": 16, "stepId": "ballot"}}


def _at(monkeypatch, pending):
    calls = []

    async def status(user=None):
        return {"phase": "eviction", "pending": pending}

    async def advance(**kw):
        calls.append(kw)
        return {"beatSeq": 2}

    monkeypatch.setattr(oe, "game_status", status)
    monkeypatch.setattr(oe, "advance_game", advance)
    return calls


@pytest.mark.parametrize("talk", ["That was a hard one to cast.", "I look over at the HOH and shrug."])
def test_talk_at_an_open_watch_step_holds_the_event_for_the_turn(monkeypatch, talk):
    """ORW-281 4a / ORW-846: an open ceremony watch step is the player's to move. Talk moves nothing, so the pre-resolve holds the event (the hold the stall belt, the drain and the narrator's
    advanceGame all read) and calls no advance. Red on main: no hold was set, and on an auth-on stack the end-of-turn stall belt read a ballot on the talk turn."""
    calls = _at(monkeypatch, _BALLOT)
    ch.event_pause_clear("u")
    _run(ch._pre_resolve_npc_ceremony("u", {"phase": "eviction", "moment": "eviction", "week": 1, "started": True, "pending": _BALLOT}, retry=False, player_msg=talk))
    assert calls == [], "talk never advances the engine"
    assert ch.event_pause_holds("u") and ch.production_is_holding("u"), "the stall belt and the drain must stand down this turn"
    assert ch.event_pause_kind("u") == "ceremony-step"
    ch.event_pause_clear("u")


def test_a_binding_card_sets_no_watch_hold(monkeypatch):
    """The player's own binding card (a vote) is not a watch step: nothing new is held (that path is unchanged)."""
    card = {"kind": "eviction-vote", "options": [{"id": "npc:1"}, {"id": "npc:2"}], "binding": True}
    calls = _at(monkeypatch, card)
    ch.event_pause_clear("u")
    _run(ch._pre_resolve_npc_ceremony("u", {"phase": "eviction", "moment": "eviction", "week": 1, "started": True, "pending": card}, retry=False, player_msg="Hmm, who do I trust?"))
    assert calls == [] and not ch.event_pause_holds("u")


def test_the_narrators_advance_during_a_watch_hold_is_answered_without_calling_the_engine(monkeypatch):
    from src import tool_implementations as ti
    called = []

    async def advance(**kw):
        called.append(kw)
        return {"beatSeq": 9}

    monkeypatch.setattr(oe, "advance_game", advance)
    ch.event_pause_begin("u", "ceremony-step")
    try:
        out = _run(ti.do_advance_game("{}", owner="u"))
    finally:
        ch.event_pause_clear("u")
    note = json.loads(out["output"])
    assert note["held"] is True and "ceremony" in note["note"] and "competition" not in note["note"], note
    assert called == []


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

