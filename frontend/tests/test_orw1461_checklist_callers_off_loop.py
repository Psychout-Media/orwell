"""ORW-1461: the season checklist's remaining synchronous callers (begin_season, mark_hold through the house-entry gate
markers, close) no longer hold the event loop when called from async code. A slowed `atomic_write_json` (1.0 s) is run through
each real async caller path while a ticking task measures how long the loop went unanswered. Roles only."""
import asyncio
import json

import pytest

from src import orwell_cast_authoring as CA
from src import orwell_season_checklist as SC
from tests.test_orw1461_saves_off_loop import LAG_LIMIT_S, SLOW_S, _max_lag, _slow, checklist_world  # noqa: F401


@pytest.fixture(autouse=True)
def _clean_markers():
    CA._HOUSE_ENTRY_GATE_BLOCKS.clear()
    yield
    CA._HOUSE_ENTRY_GATE_BLOCKS.clear()


def test_begin_season_does_not_hold_the_loop(checklist_world, monkeypatch):
    calls = []
    monkeypatch.setattr(SC, "atomic_write_json", _slow(calls))

    async def body():
        assert await SC.begin_season_async("u", hold=True)

    lag = asyncio.run(_max_lag(body))
    assert len(calls) == 1
    assert lag < LAG_LIMIT_S, f"the loop went unanswered for {lag * 1000:.0f} ms"
    assert SC.get_record("u") is not None


def test_house_entry_gate_markers_do_not_hold_the_loop(checklist_world, monkeypatch):
    SC.begin_season("u", hold=True)
    calls = []
    monkeypatch.setattr(SC, "atomic_write_json", _slow(calls))

    async def body():
        await CA.begin_house_entry_hold_async("u")
        assert CA.house_entry_gate_status("u") is not None  # the in-process marker is set
        await CA.record_house_entry_gate_block_async("u", {"authored": 1, "total": 15})
        await CA.clear_house_entry_gate_block_async("u")

    lag = asyncio.run(_max_lag(body))
    assert len(calls) >= 1  # the release is written (a re-mark of an owed hold may skip a no-change write)
    assert lag < LAG_LIMIT_S, f"the loop went unanswered for {lag * 1000:.0f} ms"
    assert CA.house_entry_gate_status("u") is None
    assert SC.get_record("u")["steps"][SC.HOUSE_HOLD]["status"] == "done"


def test_close_does_not_hold_the_loop(checklist_world, monkeypatch):
    SC.begin_season("u", hold=False)
    sid = SC.get_record("u")["sid"]
    calls = []
    monkeypatch.setattr(SC, "atomic_write_json", _slow(calls))

    async def body():
        await SC.close_async("u", "superseded", sid)

    lag = asyncio.run(_max_lag(body))
    assert len(calls) == 1
    assert lag < LAG_LIMIT_S, f"the loop went unanswered for {lag * 1000:.0f} ms"
    assert SC.get_record("u")["closed"] == "superseded"


def test_async_callers_write_the_same_bytes_as_the_sync_ones(tmp_path, monkeypatch, checklist_world):
    monkeypatch.setattr(SC.time, "time", lambda: 1000.0)
    monkeypatch.setattr(SC.uuid, "uuid4", lambda: type("U", (), {"hex": "sid"})())

    def run_sync():
        sid = SC.begin_season("u", hold=True)
        SC.mark_hold("u", True)
        SC.mark_hold("u", False, "released-by-test")
        SC.close("u", "done-with-it", sid)
        return SC.CHECKLIST_PATH.read_bytes()

    async def run_async():
        sid = await SC.begin_season_async("u", hold=True)
        await SC.mark_hold_async("u", True)
        await SC.mark_hold_async("u", False, "released-by-test")
        await SC.close_async("u", "done-with-it", sid)
        return SC.CHECKLIST_PATH.read_bytes()

    want = run_sync()
    SC.CHECKLIST_PATH.unlink()
    got = asyncio.run(run_async())
    assert got == want
    assert json.loads(got)["owners"]["u"]["closed"]


def test_back_to_back_hold_marks_end_with_the_second(checklist_world, monkeypatch):
    SC.begin_season("u", hold=True)
    monkeypatch.setattr(SC, "atomic_write_json", _slow())

    async def go():
        await SC.mark_hold_async("u", True)
        await SC.mark_hold_async("u", False, "second")

    asyncio.run(go())
    step = SC.get_record("u")["steps"][SC.HOUSE_HOLD]
    assert step["status"] == "done" and step["detail"] == "released" and step["reason"] == "second"
