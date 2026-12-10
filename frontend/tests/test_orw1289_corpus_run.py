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
        def first(self): return type("E", (), {"base_url": "https://x.invalid/v1", "owner": "role-owner"})()

    class _S:
        def query(self, *a): return _Q()
        def close(self): pass
    monkeypatch.setattr(db, "SessionLocal", lambda: _S())
    seen = {}

    def _resolve(sess, owner=None):
        seen.update(owner=owner, sess_owner=sess.owner, endpoint_id=sess.endpoint_id)
        return {}
    monkeypatch.setattr(er, "resolve_session_headers", _resolve)
    monkeypatch.setattr(st, "_seen_resolver", seen, raising=False)


def test_failing_call_is_all_fallback_and_logs_status(monkeypatch, caplog):
    _cfg(monkeypatch)
    from fastapi import HTTPException

    async def boom(**kw):
        raise HTTPException(401, "no key at https://x.invalid/v1 for you")
    with caplog.at_level(logging.WARNING):
        r = asyncio.run(run_mod.run(10, call=boom))
    assert r["fallbacks"] == 10 and r["outcomes"] == {"fallback:error": 10} and r["gatePass"] is False
    assert "HTTPException" in r["firstError"] and "status=401" in r["firstError"] and "x.invalid" not in r["firstError"] and r["errors"] == {r["firstError"]: 10}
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


def test_a_local_exception_records_its_class_and_message_without_the_address(monkeypatch):
    _cfg(monkeypatch)

    async def boom(**kw):
        raise TypeError("got an unexpected keyword at https://x.invalid/v1")
    r = asyncio.run(run_mod.run(3, call=boom))
    assert r["firstError"].startswith("TypeError ") and "unexpected keyword" in r["firstError"] and "x.invalid" not in r["firstError"]


def test_the_auth_is_resolved_as_the_endpoints_own_owner_and_id(monkeypatch):
    """An owned endpoint is found by the resolver only when the run asks as that owner and names the endpoint; with no owner it looks at shared rows alone and sends no key (the 200 fast fallbacks)."""
    import src.settings as st
    _cfg(monkeypatch)

    async def ok(**kw):
        return [{"name": "readPlayerMessage", "arguments": {"proposals": [{"kind": "talk", "words": "hi"}]}}]
    asyncio.run(run_mod.run(2, call=ok))
    assert st._seen_resolver == {"owner": "role-owner", "sess_owner": "role-owner", "endpoint_id": "e"}


def test_live_mode_runs_the_turns_own_nameless_search_check(monkeypatch):
    """ORW-1300: plain runs never made the turn's second read, so they could not show what the live check does. `live` runs the same function the turn calls; plain still makes one call per row."""
    _cfg(monkeypatch)
    from tests import _reading_corpus as corpus
    assert run_mod.parse_flag("live") == (None, "live", False) and run_mod.parse_flag("some-model live") == ("some-model", "live", False)

    def stub():
        seen = {"read": 0, "check": 0}

        async def call(**kw):
            if "verdicts" in str(kw.get("tools")):
                seen["check"] += 1
                return [{"arguments": {"verdicts": [{"number": 1, "does": False}]}}]
            seen["read"] += 1
            return [{"name": rc.TOOL_NAME, "arguments": {"proposals": [{"kind": "search", "words": "x", "sure": True, "targets": {"ids": []}}]}}]
        return seen, call
    row = corpus.rows()[:1]
    seen, call = stub()
    asyncio.run(run_mod.run(0, call=call, rows=row, confirm="live"))
    assert seen["read"] >= 1 and seen["check"] == 1
    seen, call = stub()
    asyncio.run(run_mod.run(0, call=call, rows=row))
    assert seen["read"] >= 1 and seen["check"] == 0
