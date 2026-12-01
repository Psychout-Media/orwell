"""ORW-1355 (application side): the "turn in flight" signal the updater polls stays above zero until the after-reply bookkeeping of a turn is done, and the
stop signal gives running work a bounded grace before the process goes. Roles only; no game content."""
import asyncio
import importlib
import re
from pathlib import Path

import pytest

ti = importlib.import_module("src.turn_inflight")
FRONTEND = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("ORWELL_INFLIGHT_DIR", str(tmp_path))
    for m in (ti._admitting, ti._expired, ti._pinned):
        m.clear()
    ti._registry_size = 0
    ti._tail_count = 0
    yield
    for m in (ti._admitting, ti._expired, ti._pinned):
        m.clear()
    ti._tail_count = 0


def _inflight(tmp_path):
    return int((tmp_path / "turns-in-flight").read_text().strip())


def test_a_running_after_reply_task_keeps_the_signal_above_zero_until_it_finishes(tmp_path):
    async def go():
        gate = asyncio.Event()

        async def bookkeeping():
            await gate.wait()

        task = asyncio.create_task(bookkeeping())
        ti.track_tail(task)
        assert _inflight(tmp_path) == 1, "the reply stream is over but its bookkeeping still runs"
        gate.set()
        await task
        await asyncio.sleep(0)
        assert _inflight(tmp_path) == 0
    asyncio.run(go())


def test_a_failed_or_cancelled_after_reply_task_is_released(tmp_path):
    async def go():
        async def boom():
            raise RuntimeError("x")

        async def forever():
            await asyncio.sleep(60)

        t1 = asyncio.create_task(boom())
        ti.track_tail(t1)
        t2 = asyncio.create_task(forever())
        ti.track_tail(t2)
        t2.cancel()
        await asyncio.gather(t1, t2, return_exceptions=True)
        await asyncio.sleep(0)
        assert _inflight(tmp_path) == 0
    asyncio.run(go())


def test_wait_idle_returns_zero_when_the_work_finishes_inside_the_grace(tmp_path):
    async def go():
        async def bookkeeping():
            await asyncio.sleep(0.05)

        ti.track_tail(asyncio.create_task(bookkeeping()))
        return await ti.wait_idle(2.0, poll_s=0.01)
    assert asyncio.run(go()) == 0


def test_wait_idle_is_bounded_and_reports_what_is_left(tmp_path):
    async def go():
        async def forever():
            await asyncio.sleep(60)

        t = asyncio.create_task(forever())
        ti.track_tail(t)
        left = await ti.wait_idle(0.1, poll_s=0.01)
        t.cancel()
        await asyncio.gather(t, return_exceptions=True)
        return left
    assert asyncio.run(go()) == 1


def test_wait_idle_counts_a_registered_stream_too(tmp_path):
    reg = ti.InflightRegistry()
    reg["s"] = {}
    assert asyncio.run(ti.wait_idle(0.05, poll_s=0.01)) == 1
    del reg["s"]
    assert asyncio.run(ti.wait_idle(0.05, poll_s=0.01)) == 0


def test_the_stop_handler_waits_for_running_turns_before_it_saves_and_closes():
    src = (FRONTEND / "app.py").read_text(encoding="utf-8")
    body = src[src.index("async def _shutdown_event"):]
    assert "wait_idle" in body
    assert body.index("wait_idle") < body.index("save_now"), "the grace comes first so the final snapshot includes what the turns did"


def test_the_game_turn_tail_task_is_tracked_as_in_flight():
    src = (FRONTEND / "routes" / "chat_routes.py").read_text(encoding="utf-8")
    i = src.index("_rec_task = asyncio.create_task(ensure_turn_recorded(")
    assert "track_tail(_rec_task)" in src[i:i + 900]


def test_grace_plus_graceful_window_fits_inside_the_stop_timeout(monkeypatch):
    monkeypatch.delenv("ORWELL_SHUTDOWN_GRACE_S", raising=False)
    unit = (FRONTEND.parent / "deploy" / "systemd" / "orwell-frontend.service").read_text()
    graceful = int(re.search(r"--timeout-graceful-shutdown\s+(\d+)", unit).group(1))
    stop = int(re.search(r"^TimeoutStopSec=(\d+)\s*$", unit, re.M).group(1))
    assert graceful + ti.shutdown_grace_s() < stop
    monkeypatch.setenv("ORWELL_SHUTDOWN_GRACE_S", "999")
    assert ti.shutdown_grace_s() <= 15
    monkeypatch.setenv("ORWELL_SHUTDOWN_GRACE_S", "junk")
    assert ti.shutdown_grace_s() > 0
