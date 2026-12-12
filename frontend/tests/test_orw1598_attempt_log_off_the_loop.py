"""ORW-1598: the portrait attempt log is written off the event loop, appended to (not rewritten), and still read back at once.

`log_attempt` used to read the whole log, append a line, rewrite it to a tmp file and rename it, on every attempt, all on the loop: 295-347 ms held on #4288
(the loop-lag guard in test_orw1461). Here every file write is made slow on purpose, so a hold shows on any disk.
"""
import asyncio
import importlib
import json
import threading
import time

import pytest

P = importlib.import_module("src.orwell_portraits")
G = importlib.import_module("src.loop_lag_guard")
GUARD_S = 0.25
SLOW_S = 0.6


def _flush():
    getattr(P, "flush_attempt_log", lambda: None)()


def _discard():
    getattr(P, "_discard_pending_log", lambda: None)()


@pytest.fixture
def slow_disk(monkeypatch, tmp_path):
    monkeypatch.setattr(P, "PORTRAIT_LOG_PATH", tmp_path / "portrait-log.jsonl")
    _discard()
    real = P.os.replace
    renames = []

    def slow_replace(src, dst):
        time.sleep(SLOW_S)                       # a slow disk's rename/fsync, on whichever thread runs it
        renames.append(1)
        return real(src, dst)
    monkeypatch.setattr(P.os, "replace", slow_replace)
    yield renames
    _flush()
    _discard()


def _ids():
    return [e["houseguestId"] for e in P.read_attempt_log()]


def test_logging_on_the_loop_never_holds_it_and_reads_back_at_once(slow_disk):
    async def run():
        guard = G.LoopLagGuard(threshold_s=GUARD_S)
        guard.start()
        try:
            for i in range(5):
                P.log_attempt(f"npc:{i}", ok=False, error_class="http-500", duration_ms=i)
                assert _ids() == [f"npc:{j}" for j in range(i + 1)]   # read-your-write, before any write lands
                await asyncio.sleep(0.05)
            await asyncio.sleep(0.3)
        finally:
            guard.stop()
        return guard
    guard = asyncio.run(run())
    assert G.held_s(guard) < GUARD_S, f"the event loop was held {G.held_s(guard) * 1000:.0f} ms: {guard.records}"
    assert not any("log_attempt" in f for r in guard.records for f in r.get("frames", []))
    _flush()
    assert _ids() == [f"npc:{j}" for j in range(5)]
    assert len(P.PORTRAIT_LOG_PATH.read_text().splitlines()) == 5   # on disk once, each line once


def test_a_line_is_appended_not_the_whole_file_rewritten(slow_disk):
    for i in range(3):
        P.log_attempt(f"npc:{i}", ok=True)
    first = P.PORTRAIT_LOG_PATH.read_text()
    P.log_attempt("npc:3", ok=True)
    assert P.PORTRAIT_LOG_PATH.read_text().startswith(first)   # the earlier lines are untouched
    assert len(slow_disk) == 1                                  # only the first write of the process trimmed (the file was new): no rewrite per attempt


def test_an_off_loop_entry_is_on_disk_when_it_returns(slow_disk):
    P.log_attempt("npc:9", ok=False, error_class="http-503")
    assert json.loads(P.PORTRAIT_LOG_PATH.read_text().splitlines()[-1])["houseguestId"] == "npc:9"


def test_the_last_n_come_back_across_the_file_and_the_waiting_lines(slow_disk):
    P.log_attempt("npc:0", ok=True)              # on disk
    P.log_attempt("npc:1", ok=True)

    async def on_loop():
        P.log_attempt("npc:2", ok=True)          # waiting for the writer
        assert _ids() == ["npc:0", "npc:1", "npc:2"]
        assert [e["houseguestId"] for e in P.read_attempt_log(2)] == ["npc:1", "npc:2"]
    asyncio.run(on_loop())
    _flush()
    assert _ids() == ["npc:0", "npc:1", "npc:2"]


def test_a_failed_trim_does_not_append_the_same_lines_again(slow_disk, monkeypatch):
    def broken(path):
        raise OSError("disk full")
    monkeypatch.setattr(P, "_log_trim", broken)
    P.log_attempt("npc:0", ok=True)
    P.log_attempt("npc:1", ok=True)
    P.flush_attempt_log()
    assert [e["houseguestId"] for e in map(json.loads, P.PORTRAIT_LOG_PATH.read_text().splitlines())] == ["npc:0", "npc:1"]


def test_lines_enqueued_or_evicted_while_a_batch_is_written_are_not_lost_or_repeated(slow_disk, monkeypatch):
    real = P._log_trim
    state = {"fired": False}

    def enqueue_during_write(path):
        if not state["fired"]:
            state["fired"] = True
            # enqueued from another thread while the first batch is being written (it waits for the write lock, then writes its own line)
            state["t"] = threading.Thread(target=P._log_enqueue, args=(str(P.PORTRAIT_LOG_PATH), json.dumps({"houseguestId": "npc:late"})))
            state["t"].start()
        return real(path)
    monkeypatch.setattr(P, "_log_trim", enqueue_during_write)
    P.log_attempt("npc:0", ok=True)
    P.flush_attempt_log()
    state["t"].join(10)
    P.flush_attempt_log()
    assert [e["houseguestId"] for e in P.read_attempt_log()] == ["npc:0", "npc:late"]


def test_the_cap_on_waiting_lines_drops_the_oldest_and_a_drain_in_flight_keeps_the_newer_ones(slow_disk):
    path = str(P.PORTRAIT_LOG_PATH)
    cap = 10 * P.PORTRAIT_LOG_MAX_ENTRIES
    for i in range(cap + 5):
        P._LOG_PENDING.append((path, json.dumps({"houseguestId": f"n{i}"})))
    snapshot = list(P._LOG_PENDING)               # what a drain in flight would be writing
    async def enqueue():
        P._log_enqueue(path, json.dumps({"houseguestId": "newest"}))   # on the loop, while that batch is out: evicts from the head
    with P._LOG_WRITE_LOCK:                       # a drain in flight: the writer thread cannot take the batch meanwhile
        asyncio.run(enqueue())
        gone = {id(i) for i in snapshot}
        P._LOG_PENDING[:] = [i for i in P._LOG_PENDING if id(i) not in gone]   # what the drain then removes: its own lines, by identity
        assert [json.loads(ln)["houseguestId"] for _p, ln in P._LOG_PENDING] == ["newest"]
        P._LOG_PENDING.clear()


def test_the_service_stop_flushes_waiting_lines(slow_disk):
    """The shutdown hook runs the flush off the loop: run the real `_shutdown_event` with a line still waiting for the writer thread."""
    import app as app_module

    async def stop():
        P.log_attempt("npc:5", ok=False, error_class="http-500")   # on the loop: waiting for the writer thread
        P._LOG_WAKE.clear()
        await app_module._shutdown_event()
    asyncio.run(stop())
    assert [json.loads(ln)["houseguestId"] for ln in P.PORTRAIT_LOG_PATH.read_text().splitlines()] == ["npc:5"]
