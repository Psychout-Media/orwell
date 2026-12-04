"""ORW-1281 (TC-2.4, premiere slice): a premiere arrival HELD or DEFERRED by the schedule is not a stall. Prod 03:33 (beat 82) and 04:17 (beat 109), stage entrances: the pre-reply release held the next arrival
(the last one not yet voiced, hold 1/2) -> the end-of-turn commit was deferred to the next turn's pre-reply release -> the advance stall nudge still counted -> `progression:stall-unconverted` -> S1b armed -> a forced
advance. This replays that order on the real helpers and pins that the loop consults the hold at the three seams (the nudge, the deferral's un-count, the S1b arm and force). Roles only."""
import asyncio
import importlib
import pathlib

import pytest

ch = importlib.import_module("routes.chat_helpers")
al = importlib.import_module("src.agent_loop")

USER = "u-orw1281-prem"
SRC = (pathlib.Path(__file__).resolve().parents[1] / "src" / "agent_loop.py").read_text()


def _board(n, arrived):
    return {"phase": "premiere", "pending": None, "premiere": {"entrance": {"stage": "entrances", "index": n, "total": 16, "playerPosition": 2, "playerInside": True, "arrivedNames": arrived,
                                                                            "justArrived": {"id": f"npc:{n}", "name": arrived[-1] if arrived else None}}}}


@pytest.fixture(autouse=True)
def _clean():
    stores = [ch._ARRIVALS_NAMED, ch._ARRIVALS_FRAMED, ch._ARRIVAL_VOICE_HOLDS, ch._ARRIVAL_POSTREPLY_DEFERS, ch._SCHEDULE_STEER, ch._PREMIERE_ENTRANCE_STAGE, ch._PRE_RESOLVED_ADVANCE, al._TURNS_SINCE_PROGRESS]
    for d in stores:
        d.clear()
    yield
    for d in stores:
        d.clear()


def test_the_prod_order_a_held_then_deferred_arrival_is_held_by_the_schedule_throughout(monkeypatch):
    board = _board(5, ["Arrival A", "Arrival B"])
    ch.note_premiere_turn(USER, board)
    assert ch.premiere_entrance_active(USER)
    assert ch.premiere_arrival_held_by_schedule(USER) is False, "nothing is held before the release runs"
    # 1. the pre-reply release holds: the last arrival is not yet voiced in any reply (hold 1/2)
    al._TURNS_SINCE_PROGRESS[al._belt_key(USER)] = 5
    monkeypatch.setattr(ch, "_premiere_arrival_due", lambda *a, **k: True, raising=False)
    out = asyncio.run(ch.maybe_release_premiere_arrival(USER, board, retry=False, player_msg="I look around"))
    assert out is board and ch._ARRIVAL_VOICE_HOLDS.get(ch._runway_key(USER)) == 1
    assert ch.premiere_arrival_held_by_schedule(USER) is True, "step 1: the held release is the schedule's pace"
    assert al._premiere_held_now(USER) is True
    # 2. the end-of-turn commit is deferred to the next turn's pre-reply release
    assert ch.defer_postreply_arrival_commit(USER) is True
    assert ch.premiere_arrival_held_by_schedule(USER) is True, "step 2: the deferral keeps it held"


def test_outside_the_staged_premiere_nothing_is_held():
    assert ch.premiere_arrival_held_by_schedule(USER) is False
    assert al._premiere_held_now(USER) is False


def test_a_deferral_alone_holds_and_the_pre_reply_release_clears_it(monkeypatch):
    ch.note_premiere_turn(USER, _board(5, ["Arrival A"]))
    assert ch.defer_postreply_arrival_commit(USER) is True
    assert ch.premiere_arrival_held_by_schedule(USER) is True
    ch._ARRIVAL_POSTREPLY_DEFERS.clear()
    assert ch.premiere_arrival_held_by_schedule(USER) is False


def test_the_loop_consults_the_hold_at_the_nudge_the_deferral_the_arm_and_the_force():
    assert "if _want_advance and _premiere_held_now(owner):" in SRC  # the stall nudge never counts for a held arrival (it clears _want_advance, so the pinned advance gate stays as it was)
    i = SRC.index('_note_belt(owner, "premiere-arrival-postreply-deferred")')
    assert "_turn_advance_nudges = max(0, _turn_advance_nudges - 1)" in SRC[i - 700:i]  # the deferral un-counts the trigger
    assert "_ADVANCE_STALL_LEVEL[_sl_key] = _level" in SRC[i - 700:i]
    j = SRC.index('_arm_advance_escalation(owner, "stall-nudges-unconverted")')
    assert "premiere_arrival_held_by_schedule(owner)" in SRC[j - 400:j]  # S1b never arms off a held arrival
    k = SRC.index("_ch_esc.advance_escalation_armed(owner)")
    assert "premiere_arrival_held_by_schedule(owner)" in SRC[k:k + 300]  # nor forces while one is held
