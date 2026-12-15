"""ORW-1450: "wait until the veto ceremony" while the veto competition is the next scheduled event ends AT the competition (the engine's wait runs to the next event, never past it). The steer
then carries one engine-fact line saying the wait stopped at the other event. Public board fields only (`daySchedule.next`). Roles only."""
import asyncio

import pytest

from routes import chat_helpers as ch
from src import orwell_engine

NOT_NAMED = "NOT at the"
RES = {"ok": True, "stopReason": "event-due", "minutes": 360, "spanWords": "six hours", "beats": 8, "beatSeq": 9}


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _wait(monkeypatch, msg, nxt):
    async def fake(expected_beat_seq=None, max_beats=None, user=None, **_kw):
        return dict(RES)

    monkeypatch.setattr(orwell_engine, "hang_out", fake)
    ch._HANGOUT_STEER.clear()
    board = {"started": True, "daySchedule": {"next": nxt, "phase": "afternoon", "due": False}}
    assert _run(ch.maybe_hang_out("u1450", board, msg)) is True
    return ch._HANGOUT_STEER[ch._runway_key("u1450")]


def test_a_named_event_that_is_not_the_stopping_event_gets_the_line(monkeypatch):
    steer = _wait(monkeypatch, "wait until the veto ceremony", "veto competition")
    assert NOT_NAMED in steer and "veto ceremony" in steer and "stopped at the veto competition" in steer
    assert "About six hours passed (360 in-game minutes)" in steer  # the elapsed time is still told


def test_the_engines_own_milestone_key_compares_the_same(monkeypatch):
    assert NOT_NAMED in _wait(monkeypatch, "hang out until the veto ceremony", "veto-competition")


@pytest.mark.parametrize("msg,nxt", [
    ("wait until the veto competition", "veto competition"),
    ("hang out until the veto comp is called", "veto-competition"),
    ("wait until the nominations", "nomination ceremony"),
])
def test_a_named_event_that_matches_adds_no_line(monkeypatch, msg, nxt):
    assert NOT_NAMED not in _wait(monkeypatch, msg, nxt)


@pytest.mark.parametrize("msg", ["hang out until production calls", "wait until the next event", "chill for a while until something happens"])
def test_a_wait_with_no_named_event_is_unchanged(monkeypatch, msg):
    steer = _wait(monkeypatch, msg, "veto competition")
    assert NOT_NAMED not in steer and steer == ch._hang_out_steer(dict(RES))


def test_no_schedule_on_the_board_adds_nothing():
    assert ch._wait_stopped_short_line("wait until the veto ceremony", None) == ""
    assert ch._wait_stopped_short_line("wait until the veto ceremony", {"phase": "afternoon"}) == ""
