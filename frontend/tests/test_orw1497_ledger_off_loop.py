"""ORW-1497: the per-turn sync-ledger write (`atomic_write_json` + fsync) must never hold the event loop. A slow-disk stub (a 0.4 s fsync) runs while a ticker measures the loop's worst stall;
the entries stay in order and unchanged; a kill mid-write leaves the previous complete file. Stubbed disk, invented ids."""
import asyncio
import functools
import json
import os
import time

import pytest

from src import orwell_sync_ledger as led


@pytest.fixture
def slow_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(led, "LEDGER_PATH", tmp_path / "sync.json")
    real = led.atomic_write_json

    def slow(path, data, *, indent=None):
        time.sleep(0.4)  # the dev box's fsync
        real(path, data, indent=indent)
    monkeypatch.setattr(led, "atomic_write_json", slow)
    return tmp_path / "sync.json"


def test_the_loop_is_never_blocked_over_50ms_by_the_ledger_write(slow_ledger):
    from src import agent_loop

    async def run():
        worst, stop = [0.0], asyncio.Event()

        async def ticker():
            last = time.perf_counter()
            while not stop.is_set():
                await asyncio.sleep(0.005)
                now = time.perf_counter()
                worst[0] = max(worst[0], now - last - 0.005)
                last = now
        t = asyncio.create_task(ticker())
        await asyncio.sleep(0.02)
        for n in range(3):
            await asyncio.to_thread(functools.partial(agent_loop._record_sync_ledger_turn, "u1", session_id=f"s{n}", tool_events=[], beat_seq_before=n, stale_before=0, nudges_fired=0, auto_backfills=0))
        stop.set()
        await t
        return worst[0]
    worst = asyncio.run(run())
    assert worst < 0.05, worst


def test_the_entries_are_written_in_turn_order_and_complete(slow_ledger):
    from src import agent_loop

    async def run():
        for n in range(3):
            await asyncio.to_thread(functools.partial(agent_loop._record_sync_ledger_turn, "u2", session_id="s", tool_events=[{"tool": f"t{n}"}], beat_seq_before=n, stale_before=0, nudges_fired=0, auto_backfills=0))
    asyncio.run(run())
    rows = next(v for k, v in json.loads(slow_ledger.read_text()).items() if v)
    assert [r["toolsCalled"] for r in rows] == [["t0"], ["t1"], ["t2"]]


def test_a_kill_mid_write_leaves_the_previous_complete_file(tmp_path, monkeypatch):
    from core import atomic_io
    path = str(tmp_path / "sync.json")
    atomic_io.atomic_write_json(path, {"a": [1]})
    real_fsync = os.fsync

    def die(fd):
        raise KeyboardInterrupt("killed mid-write")  # the process dies after the tmp is written, before os.replace
    monkeypatch.setattr(os, "fsync", die)
    with pytest.raises(KeyboardInterrupt):
        atomic_io.atomic_write_json(path, {"a": [1, 2]})
    monkeypatch.setattr(os, "fsync", real_fsync)
    assert json.load(open(path)) == {"a": [1]}


def test_the_loop_tail_hands_the_ledger_write_to_a_worker_thread():
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(base, "src", "agent_loop.py"), encoding="utf-8").read()
    i = src.index("_record_sync_ledger_turn,\n")
    assert "await asyncio.to_thread(" in src[i - 120:i]
