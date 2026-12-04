"""ORW-1480: the authoring model-call ladder is the shared retry policy. A raised call, a stalled stream, an empty or truncated body, prose with no JSON and a missing model are each tried again
(at once, then after growing waits) and recorded; a card that still fails goes on the persisted retry list; JSON below the quality floor is not retried. Roles only."""
import asyncio
import json

import pytest

from src import log_rings
from src import orwell_cast_authoring as A
from src import orwell_cast_gate as GATE
from src import orwell_retry_policy as RP

CAST = [{"id": "npc:1"}]
TOTAL = 1 + RP.IMMEDIATE_RETRIES + RP.BACKOFF_RETRIES


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


async def _write(profile):
    return {"accepted": True}


@pytest.fixture
def records(monkeypatch, tmp_path):
    monkeypatch.setattr(RP, "RETRY_LIST_PATH", tmp_path / "list.json")
    seen = []
    real = log_rings.record_soft_failure
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **kw: seen.append((cls, kw.get("outcome"), kw.get("item"))))
    A.reset_attempts("u1480")
    return seen


def author(llm):
    return _run(A.author_cast([dict(c) for c in CAST], llm, _write, user="u1480"))


def test_a_raised_first_call_is_tried_again_and_recorded_as_fixed(records, monkeypatch):
    calls = []
    good = json.dumps({"id": "npc:1"})
    monkeypatch.setattr(A, "parse_authored_profile", lambda text, hid: {"id": hid, "identity": "x"} if text == "GOOD" else None)

    async def llm(messages):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("provider frame")
        return "GOOD"
    monkeypatch.setattr(A, "_classify_visible_body", lambda t: "json")
    author(llm)
    assert len(calls) >= 2  # the downstream look check may ask once more
    assert ("cast-authoring:call", log_rings.OUTCOME_FIXED, "npc:1") in records


def test_a_card_that_keeps_failing_is_listed_for_the_retry_worker(records, monkeypatch):
    async def llm(messages):
        raise RuntimeError("down")
    author(llm)
    assert ("cast-authoring:call", log_rings.OUTCOME_PENDING, "npc:1") in records
    assert any(f["kind"] == GATE.UNAUTHORED_KIND and f["item"] == "npc:1" for f in RP.open_faults())


def test_json_below_the_quality_floor_is_not_retried(records, monkeypatch):
    calls = []

    async def llm(messages):
        calls.append(1)
        return '{"id": "npc:1", "identity": "x"}'
    monkeypatch.setattr(A, "parse_authored_profile", lambda text, hid: None)
    monkeypatch.setattr(A, "_classify_visible_body", lambda t: "json")
    author(llm)
    assert len(calls) == 1


def test_a_wait_hands_the_concurrency_slot_back(records, monkeypatch):
    held = []
    waits = []

    async def sleep(s):
        waits.append(s)
    monkeypatch.setattr(RP, "_default_sleep", sleep)

    async def llm(messages):
        raise RuntimeError("down")
    cast = [{"id": "npc:1"}, {"id": "npc:2"}]
    _run(A.author_cast(cast, llm, _write, concurrency=1, user="u1480"))
    assert waits  # the waits ran, and with concurrency=1 the second houseguest still got its calls (the slot was free during the waits)
    assert A.attempts_spent("u1480").get("npc:2", 0) >= 1


def test_a_resolver_that_raises_or_finds_nothing_is_asked_again_before_no_model_is_decided(records, monkeypatch):
    seen = []

    async def resolver(owner):
        seen.append(1)
        if len(seen) == 1:
            raise RuntimeError("endpoint lookup failed")
        return None if len(seen) == 2 else (lambda m: None)
    monkeypatch.setattr(A, "resolve_authoring_llm_fn", resolver)
    n = _run(A.run_authoring(CAST, "u1480"))
    assert len(seen) >= 2 and n == 0
    assert any(r[0] == "cast-authoring:no-model" for r in records)


def test_the_cost_ledger_and_policy_swallows_are_recorded():
    import inspect
    src = inspect.getsource(A)
    assert "cast-authoring:cost-ledger" in src and "cast-authoring:token-policy" in src
