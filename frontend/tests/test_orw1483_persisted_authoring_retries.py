"""ORW-1483 - authoring retries ride the persisted retry list (growing waits, a named cap), not the in-memory attempt cap or the poll debounce. Fakes only."""
import asyncio

import pytest

from src import log_rings
from src import orwell_cast_authoring as A
from src import orwell_cast_gate as G
from src import orwell_retry_policy as rp


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    monkeypatch.setattr(rp, "RETRY_LIST_PATH", tmp_path / "orwell_retry_list.json")
    seen = []
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **kw: seen.append((cls, str(exc), kw)))
    return seen


def listed():
    return [v for v in rp._load().values() if v["kind"] == "unauthored-card"]


def test_reset_attempts_for_clears_one_card_only():
    A._attempt_ledger.clear()
    A._attempt_ledger["u"] = {"npc:1": A._ATTEMPT_CAP, "npc:2": 3}
    A.reset_attempts_for("u", "npc:1")
    assert not A._given_up("u", "npc:1") and A._attempt_ledger["u"]["npc:2"] == 3
    A._attempt_ledger.clear()


def test_the_worker_redo_clears_the_spent_budget_before_the_backfill(monkeypatch):
    import routes.orwell_routes as rr
    from src import orwell_engine
    A._attempt_ledger.clear()
    A._attempt_ledger["u"] = {"npc:1": A._ATTEMPT_CAP}
    seen = {}

    async def gs(user=None):
        return {"started": True}

    async def bf(ids, owner):
        seen["spent_at_call"] = A._given_up("u", "npc:1")
        return 1
    monkeypatch.setattr(orwell_engine, "get_game_state", gs)
    monkeypatch.setattr(rr, "roster_cards", lambda st, o: [{"id": "npc:1"}])
    monkeypatch.setattr(A, "unauthored_ids", lambda *a, **k: ["npc:1"])
    monkeypatch.setattr(A, "backfill_unauthored", bf)
    run(G._redo_unauthored_card("u", "npc:1", {}))
    assert seen["spent_at_call"] is False  # the in-memory cap no longer ends the retries
    A._attempt_ledger.clear()


def test_an_incomplete_backfill_run_lists_the_unauthored_cards(monkeypatch):
    from src import orwell_engine

    async def pc(owner):
        return {"started": True, "house": [{"id": "npc:1"}, {"id": "npc:2"}]}

    async def ra(subset, user, on_authored=None):
        on_authored("npc:1")  # npc:2 is not authored
        return 1
    monkeypatch.setattr(A, "pipeline_cast_for", pc)
    monkeypatch.setattr(A, "run_authoring", ra)
    monkeypatch.setattr(A, "_claim_authoring", lambda u, ids: set(ids))
    monkeypatch.setattr(A, "_release_authoring", lambda u, ids: None)
    import src.orwell_portraits as P
    monkeypatch.setattr(P, "kickoff_authored_reshoot", lambda h, u: None)
    assert run(A.backfill_unauthored(["npc:1", "npc:2"], "u")) == 1
    assert [v["item"] for v in listed()] == ["npc:2"]
    assert listed()[0]["reason"] == "backfill-incomplete"
