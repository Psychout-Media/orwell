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


def test_a_cancel_during_the_checklist_write_never_leaves_the_marker_stuck(checklist_world, monkeypatch):
    SC.begin_season("u", hold=True)
    asyncio.run(CA.begin_house_entry_hold_async("u"))
    CA._GATE_STRAGGLER["u"] = {"x": 1}
    assert CA.house_entry_gate_status("u") is not None
    monkeypatch.setattr(SC, "atomic_write_json", _slow())

    async def go():
        t = asyncio.create_task(CA.clear_house_entry_gate_block_async("u"))
        await asyncio.sleep(0.2)  # the checklist write is on its worker thread
        assert CA.house_entry_gate_status("u") is not None  # not cleared before the write is done
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t

    asyncio.run(go())
    assert CA.house_entry_gate_status("u") is None
    assert "u" not in CA._GATE_STRAGGLER


def test_a_status_poll_during_a_slow_begin_season_never_claims_started(monkeypatch, run):
    """The hold marker is stamped (tool_implementations, right after the committed create) before `begin_season_async` is awaited."""
    from tests import test_1336_gate_residuals as G
    real = SC.begin_season
    seen = []

    def slow_begin(owner, *, hold):
        import time as _t
        seen.append(1)
        _t.sleep(0.3)
        return real(owner, hold=hold)
    monkeypatch.setattr(SC, "begin_season", slow_begin)
    G.test_status_projection_never_claims_started_during_a_slow_hold(monkeypatch, run)
    assert seen, "the slowed begin_season was never reached"


def test_release_hold_async_matches_the_sync_release(checklist_world, monkeypatch):
    monkeypatch.setattr(SC, "kick_owed_steps", lambda owner: [])
    SC.begin_season("u", hold=True)
    asyncio.run(CA.begin_house_entry_hold_async("u"))
    out = asyncio.run(SC.release_hold_async("u", "admin-release"))
    assert out == {"released": True, "owner": "u", "kicked": []}
    assert CA.house_entry_gate_status("u") is None
    assert SC.get_record("u")["steps"][SC.HOUSE_HOLD]["reason"] == "admin-release"
    assert asyncio.run(SC.release_hold_async("u"))["reason"] == "no-hold-active"
