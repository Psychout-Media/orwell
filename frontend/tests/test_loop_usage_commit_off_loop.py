"""ORW-1536: the per-turn token-usage commit runs off the event loop, writing the same rows, committed before the caller moves on."""
import asyncio
import re
import time
from pathlib import Path

import routes.chat_helpers as ch
from core.database import SessionLocal, Session as DBSession

_ROUTES = Path(ch.__file__).resolve().parent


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


def test_usage_commit_never_blocks_the_loop(monkeypatch):
    real = ch.SessionLocal

    class _Slow:
        def __init__(self):
            self._s = real()

        def __getattr__(self, n):
            return getattr(self._s, n)

        def commit(self):
            time.sleep(1.0)
            return self._s.commit()

    monkeypatch.setattr(ch, "SessionLocal", _Slow)
    _seed("loop-usage-1", 5, 7)

    async def run():
        worst = 0.0
        stop = False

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
        await ch.accumulate_token_usage_off_loop("loop-usage-1", {"input_tokens": 3, "output_tokens": 4})
        stop = True
        await t
        return worst

    worst = asyncio.run(run())
    assert worst < 0.5, f"the loop was blocked {worst:.2f}s by the usage commit"
    assert _totals("loop-usage-1") == (8, 11), "committed by the time the await returned"


def test_off_loop_rows_match_the_sync_write():
    _seed("loop-usage-a", 1, 2)
    _seed("loop-usage-b", 1, 2)
    m = {"input_tokens": 10, "output_tokens": 20}
    ch.accumulate_token_usage("loop-usage-a", m)
    asyncio.run(ch.accumulate_token_usage_off_loop("loop-usage-b", m))
    assert _totals("loop-usage-a") == _totals("loop-usage-b") == (11, 22)


def test_both_stream_call_sites_commit_off_loop_before_post_tasks():
    src = (_ROUTES / "chat_routes.py").read_text()
    pat = re.compile(r"await accumulate_token_usage_off_loop\(session, last_metrics\)[^\n]*\n\s+run_post_response_tasks\(")
    assert len(pat.findall(src)) == 2
    assert src.count("usage_accumulated=True") == 2
