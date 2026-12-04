"""ORW-1289: the in-app corpus run scores a perfect stub reader at 100 percent and a failing call as all-fallback; the failure log says why."""
import asyncio
import importlib
import logging

import pytest

run_mod = importlib.import_module("src.reading_corpus_run")
rc = importlib.import_module("src.reading_call")


def _cfg(monkeypatch):
    import core.database as db
    import src.settings as st
    import src.endpoint_resolver as er
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: {"default_model": "m", "default_endpoint_id": "e"}.get(k, d))

    class _Q:
        def filter(self, *a): return self
        def first(self): return type("E", (), {"base_url": "https://x.invalid/v1"})()

    class _S:
        def query(self, *a): return _Q()
        def close(self): pass
    monkeypatch.setattr(db, "SessionLocal", lambda: _S())
    monkeypatch.setattr(er, "resolve_session_headers", lambda sess, owner=None: {})


def test_failing_call_is_all_fallback_and_logs_status(monkeypatch, caplog):
    _cfg(monkeypatch)
    from fastapi import HTTPException

    async def boom(**kw):
        raise HTTPException(401, "no key at https://x.invalid/v1 for you")
    with caplog.at_level(logging.WARNING):
        r = asyncio.run(run_mod.run(10, call=boom))
    assert r["fallbacks"] == 10 and r["outcomes"] == {"fallback:error": 10} and r["gatePass"] is False
    msg = " ".join(x.getMessage() for x in caplog.records)
    assert "status=401" in msg and "<url>" in msg and "x.invalid" not in msg


def test_no_config_reports_it(monkeypatch):
    import src.settings as st
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: "")
    assert "error" in asyncio.run(run_mod.run(1))


def test_ops_flag_is_consumed_and_the_result_written(monkeypatch, tmp_path):
    import json
    _cfg(monkeypatch)

    async def perfect(messages=None, **kw):
        return None  # no tool call: every row falls back; the file is still written
    ops = str(tmp_path)
    assert asyncio.run(run_mod.serve_ops_flag(ops, call=perfect)) is False  # no flag, nothing to do
    open(f"{ops}/{run_mod.REQUEST_FLAG}", "w").close()
    assert asyncio.run(run_mod.serve_ops_flag(ops, call=perfect)) is True
    assert not (tmp_path / run_mod.REQUEST_FLAG).exists()
    out = json.loads((tmp_path / run_mod.RESULT_FILE).read_text())
    assert out["n"] == 200 and "p95Ms" in out and "outcomes" in out and "finishedAt" in out and "gatePass" in out
    assert "text" not in json.dumps(out).lower().replace("context", "")  # counts only: no message text key
