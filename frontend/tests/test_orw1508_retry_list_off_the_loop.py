"""ORW-1508: the retry list is written off the event loop, in order, and still read back at once.

The list is persisted with atomic_write_json (a tmp file, an fsync, a rename). `defer_now` from a cast stage and the worker's own
attempts run on the event loop, and that fsync held every socket: the fe-unit 8-worker run of #3883 caught 4.3 s in test_orw1461
(`_note_generation_failure -> defer_now -> enqueue -> _save`). Here every write is made slow on purpose (0.6 s), so a hold shows on any disk.
"""
import asyncio
import importlib
import json
import time

import pytest

rp = importlib.import_module("src.orwell_retry_policy")
G = importlib.import_module("src.loop_lag_guard")
GUARD_S = 0.25
SLOW_WRITE_S = 0.6


@pytest.fixture
def slow_disk(monkeypatch, tmp_path):
    monkeypatch.setattr(rp, "RETRY_LIST_PATH", tmp_path / "retry_list.json")
    real = rp.atomic_write_json
    writes = []

    def slow(path, data, **kw):
        time.sleep(SLOW_WRITE_S)                 # a slow disk's fsync, on whichever thread runs it
        writes.append([k for k in data.get("items", {})])
        return real(path, data, **kw)
    monkeypatch.setattr(rp, "atomic_write_json", slow)
    yield writes
    rp._discard_pending()


def _defer(i):
    return rp.defer_now("cast-authoring:test", "slow-disk", kind="test-kind", owner="u", item=f"npc:{i}", substitute="seeded-brief")


def test_deferring_on_the_loop_never_holds_it_and_the_items_read_back_at_once(slow_disk):
    async def run():
        guard = G.LoopLagGuard(threshold_s=GUARD_S)
        guard.start()
        try:
            for i in range(3):
                assert _defer(i)
                assert {f["item"] for f in rp.open_faults()} >= {f"npc:{j}" for j in range(i + 1)}  # read-your-write, before any write lands
                await asyncio.sleep(0.05)
            await asyncio.sleep(0.3)             # let the watcher see the loop answer again
        finally:
            guard.stop()
        return guard
    guard = asyncio.run(run())
    assert G.held_s(guard) < GUARD_S, f"the event loop was held {G.held_s(guard) * 1000:.0f} ms (host delay {guard.max_watch_oversleep_s * 1000:.0f} ms): {guard.records}"
    assert not any("_save" in f or "atomic_write_json" in f for r in guard.records for f in r.get("frames", []))
    rp.flush()
    on_disk = json.loads(rp.RETRY_LIST_PATH.read_text())["items"]
    assert sorted(v["item"] for v in on_disk.values()) == ["npc:0", "npc:1", "npc:2"]   # the newest snapshot is the one on disk
    assert slow_disk and all(len(a) <= len(b) for a, b in zip(slow_disk, slow_disk[1:])), slow_disk  # never an older list over a newer


def test_a_save_off_the_loop_is_on_disk_when_it_returns(slow_disk):
    assert _defer(7)
    on_disk = json.loads(rp.RETRY_LIST_PATH.read_text())["items"]
    assert [v["item"] for v in on_disk.values()] == ["npc:7"]


def test_an_off_loop_save_after_a_pending_loop_save_keeps_the_newer_list(slow_disk):
    async def on_loop():
        _defer(1)                                # pending, written by the writer thread
    asyncio.run(on_loop())
    _defer(2)                                    # off the loop: written now, after the write in flight
    rp.flush()
    time.sleep(SLOW_WRITE_S + 0.2)               # any late writer pass must not put the older list back
    on_disk = json.loads(rp.RETRY_LIST_PATH.read_text())["items"]
    assert sorted(v["item"] for v in on_disk.values()) == ["npc:1", "npc:2"]


def test_the_service_stop_flushes_a_pending_snapshot(slow_disk):
    """uvicorn re-raises SIGTERM after its graceful shutdown with the default handler restored, so atexit never runs on a service stop:
    the app's shutdown hook is what writes a snapshot still pending on the writer thread."""
    import pathlib
    app_src = (pathlib.Path(__file__).resolve().parents[1] / "app.py").read_text()
    hook = app_src.split("async def _shutdown_event():", 1)[1].split("\nasync def ", 1)[0].split("\ndef ", 1)[0]
    assert "_rp_shutdown.flush" in hook, "the shutdown hook no longer flushes the retry list"

    async def on_loop():
        rp._WRITER["wake"].clear()
        _defer(5)
    rp._discard_pending()
    asyncio.run(on_loop())
    rp.flush()                                   # what the hook runs (off the loop)
    on_disk = json.loads(rp.RETRY_LIST_PATH.read_text())["items"]
    assert [v["item"] for v in on_disk.values()] == ["npc:5"]
