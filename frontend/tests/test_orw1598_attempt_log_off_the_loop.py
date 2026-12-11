"""ORW-1598: the portrait attempt log is written off the event loop, appended to (not rewritten), and still read back at once.

`log_attempt` used to read the whole log, append a line, rewrite it to a tmp file and rename it, on every attempt, all on the loop: 295-347 ms held on #4288
(the loop-lag guard in test_orw1461). Here every file write is made slow on purpose, so a hold shows on any disk.
"""
import asyncio
import importlib
import json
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


def test_the_service_stop_flushes_waiting_lines():
    src = open("app.py", encoding="utf-8").read()
    assert "flush_attempt_log" in src.split("async def _shutdown_event", 1)[1][:6000]
