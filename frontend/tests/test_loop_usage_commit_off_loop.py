"""ORW-1536: the per-turn token-usage commit runs off the event loop, writing the same rows, committed before the caller moves on."""
import asyncio
import re
import time
from pathlib import Path

import routes.chat_helpers as ch
from core.database import SessionLocal, Session as DBSession


def _seed(sid, tin=0, tout=0):
    db = SessionLocal()
    try:
        db.add(DBSession(id=sid, name="s", endpoint_url="", model="", owner="u", message_count=0,
                         total_input_tokens=tin, total_output_tokens=tout))
        db.commit()
    finally:
        db.close()


def _totals(sid):
    db = SessionLocal()
    try:
        r = db.query(DBSession).filter(DBSession.id == sid).first()
        return r.total_input_tokens, r.total_output_tokens
    finally:
        db.close()



class _Sess:
    def __init__(self, sid):
        self.id, self.model, self.endpoint_url, self.headers = sid, "m", "", {}
        self.history, self.name = [], "a stable, already-named session"


class _Hooks:
    def __init__(self):
        self.fired = 0

    async def fire(self, *a, **k):
        self.fired += 1


def _post(sid, hooks, metrics):
    ch.run_post_response_tasks(_Sess(sid), None, sid, "hi", "reply", metrics, {}, None, None, hooks, owner="u")


def _slow_commit(monkeypatch, seconds=1.0, fail=False):
    real = ch.SessionLocal

    class _Slow:
        def __init__(self):
            self._s = real()

        def __getattr__(self, n):
            return getattr(self._s, n)

        def commit(self):
            time.sleep(seconds)
            if fail:
                raise RuntimeError("disk")
            return self._s.commit()

    monkeypatch.setattr(ch, "SessionLocal", _Slow)


async def _drain():
    while ch._USAGE_TASKS:
        await asyncio.gather(*list(ch._USAGE_TASKS), return_exceptions=True)
    await asyncio.sleep(0)


def test_usage_commit_never_blocks_the_loop(monkeypatch):
    _slow_commit(monkeypatch)
    _seed("loop-usage-1", 5, 7)

    async def run():
        worst, stop = 0.0, False

        async def ticker():
            nonlocal worst
            last = time.monotonic()
            while not stop:
                await asyncio.sleep(0.02)
                now = time.monotonic()
                worst = max(worst, now - last)
                last = now

        t = asyncio.create_task(ticker())
        await asyncio.sleep(0.1)
        _post("loop-usage-1", _Hooks(), {"input_tokens": 3, "output_tokens": 4})
        await _drain()
        stop = True
        await t
        return worst

    worst = asyncio.run(run())
    assert worst < 0.5, f"the loop was blocked {worst:.2f}s by the usage commit"
    assert _totals("loop-usage-1") == (8, 11)


def test_rows_match_the_inline_write():
    _seed("loop-usage-a", 1, 2)
    _seed("loop-usage-b", 1, 2)
    m = {"input_tokens": 10, "output_tokens": 20}
    ch.accumulate_token_usage("loop-usage-a", m)  # the old inline write

    async def run():
        _post("loop-usage-b", _Hooks(), m)
        await _drain()

    asyncio.run(run())
    assert _totals("loop-usage-a") == _totals("loop-usage-b") == (11, 22)


def test_no_running_loop_still_writes_inline():
    _seed("loop-usage-c", 0, 0)
    ch._schedule_token_usage("loop-usage-c", {"input_tokens": 2, "output_tokens": 3})
    assert _totals("loop-usage-c") == (2, 3)


def test_a_failing_usage_write_does_not_stop_the_post_tasks(monkeypatch):
    _slow_commit(monkeypatch, seconds=0.0, fail=True)
    _seed("loop-usage-f", 0, 0)
    hooks = _Hooks()

    async def run():
        _post("loop-usage-f", hooks, {"input_tokens": 1, "output_tokens": 1})
        await _drain()

    asyncio.run(run())
    assert hooks.fired == 1
    assert _totals("loop-usage-f") == (0, 0)


def test_cancelling_the_caller_during_the_usage_write_does_not_skip_the_post_tasks(monkeypatch):
    _slow_commit(monkeypatch, seconds=0.5)
    _seed("loop-usage-x", 0, 0)
    hooks = _Hooks()

    async def run():
        async def caller():
            _post("loop-usage-x", hooks, {"input_tokens": 4, "output_tokens": 4})
            await asyncio.sleep(10)

        t = asyncio.create_task(caller())
        await asyncio.sleep(0.1)
        t.cancel()
        await asyncio.gather(t, return_exceptions=True)
        await _drain()

    asyncio.run(run())
    assert hooks.fired == 1
    assert _totals("loop-usage-x") == (4, 4)


def test_concurrent_usage_writes_lose_no_tokens():
    """Two quick turns write on two worker threads: the totals must be the sum of both (no lost update)."""
    _seed("loop-usage-race")

    async def go():
        await asyncio.gather(*[asyncio.to_thread(ch.accumulate_token_usage, "loop-usage-race", {"input_tokens": 3, "output_tokens": 1}) for _ in range(20)])
    asyncio.run(go())
    assert _totals("loop-usage-race") == (60, 20)


def test_a_failed_usage_write_is_logged_with_the_session_id(caplog, monkeypatch):
    _seed("loop-usage-fail")

    class _Boom:
        def query(self, *a, **k):
            raise RuntimeError("db locked")

        def rollback(self):
            pass

        def close(self):
            pass
    monkeypatch.setattr(ch, "SessionLocal", lambda: _Boom())
    with caplog.at_level("WARNING"):
        ch.accumulate_token_usage("loop-usage-fail", {"input_tokens": 2, "output_tokens": 2})
    assert any("loop-usage-fail" in r.getMessage() and "RuntimeError" in r.getMessage() for r in caplog.records)
