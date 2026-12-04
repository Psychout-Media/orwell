"""ORW-1482 - authoring write-back, callbacks, photo sheet and dedupe: failures retry and are recorded. Fakes only."""
import asyncio

import pytest

from src import log_rings
from src import orwell_cast_authoring as A
from src import orwell_retry_policy as rp


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    monkeypatch.setattr(rp, "RETRY_LIST_PATH", tmp_path / "orwell_retry_list.json")
    seen = []
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **kw: seen.append((cls, str(exc), kw)))
    return seen


def listed(kind):
    return [v for v in rp._load().values() if v["kind"] == kind]


CARD = {"id": "npc:1", "physicalCharacteristics": {"wardrobe": ["a"], "onCamera": "x"}}


def test_a_dedupe_step_whose_writer_gives_nothing_is_listed(monkeypatch, _iso):
    async def writer(card, taken, llm):
        return {}, ["wardrobe-shape"]
    monkeypatch.setattr(A, "write_photo_sheet", writer)
    monkeypatch.setattr(A, "photo_sheet_taken", lambda cards: {"mainPieces": ["a"], "spots": {}})
    monkeypatch.setattr(A, "main_piece_key", lambda x: x)
    taken = {"mainPieces": ["a"], "spots": {}}

    async def look(h, f):
        return {"accepted": True}
    run(A._dedupe_one(dict(CARD), taken, None, look, owner="u"))
    assert [v["item"] for v in listed(A.SHEET_KIND)] == ["npc:1"]
    assert any(x[2].get("outcome") == log_rings.OUTCOME_PENDING for x in _iso)


def test_a_refused_look_write_is_listed_not_silent(monkeypatch):
    async def writer(card, taken, llm):
        return {"wardrobe": ["b"]}, []
    monkeypatch.setattr(A, "write_photo_sheet", writer)
    monkeypatch.setattr(A, "photo_sheet_taken", lambda cards: {"mainPieces": ["a"], "spots": {}})
    monkeypatch.setattr(A, "main_piece_key", lambda x: x)

    async def look(h, f):
        return {"accepted": False}
    run(A._dedupe_one(dict(CARD), {"mainPieces": ["a"], "spots": {}}, None, look, owner="u"))
    assert listed(A.SHEET_KIND)


def test_a_dedupe_step_that_raises_is_listed(monkeypatch):
    async def writer(card, taken, llm):
        raise RuntimeError("x")
    monkeypatch.setattr(A, "write_photo_sheet", writer)
    monkeypatch.setattr(A, "photo_sheet_taken", lambda cards: {"mainPieces": ["a"], "spots": {}})
    monkeypatch.setattr(A, "main_piece_key", lambda x: x)
    run(A._dedupe_one(dict(CARD), {"mainPieces": ["a"], "spots": {}}, None, None, owner="u"))
    assert listed(A.SHEET_KIND)


def test_the_sheet_redo_writes_a_clean_sheet_and_fails_while_it_is_not(monkeypatch):
    import routes.orwell_routes as rr
    from src import orwell_engine

    async def cast(o):
        return {"started": True}

    async def llm_fn(o):
        return object()
    monkeypatch.setattr(A, "pipeline_cast_for", cast)
    monkeypatch.setattr(A, "resolve_authoring_llm_fn", llm_fn)
    monkeypatch.setattr(rr, "roster_cards", lambda st, o: [dict(CARD)])
    monkeypatch.setattr(A, "photo_sheet_taken", lambda cards: {"mainPieces": [], "spots": {}})
    out = {"v": ({}, [])}

    async def writer(card, taken, llm):
        return out["v"]
    monkeypatch.setattr(A, "write_photo_sheet", writer)
    with pytest.raises(rp.RetryFailure):
        run(A._redo_photo_sheet("u", "npc:1", {}))
    out["v"] = ({"wardrobe": ["b"]}, ["still-bad"])
    with pytest.raises(rp.RetryFailure):
        run(A._redo_photo_sheet("u", "npc:1", {}))
    out["v"] = ({"wardrobe": ["b"]}, [])
    wrote = []

    async def rle(h, f, user=None):
        wrote.append(h)
        return {"accepted": True}
    monkeypatch.setattr(orwell_engine, "record_look_extras", rle)
    run(A._redo_photo_sheet("u", "npc:1", {}))
    assert wrote == ["npc:1"]


def test_the_sheet_kind_is_registered_and_the_module_is_loaded_by_the_worker():
    assert "src.orwell_cast_authoring" in rp.HANDLER_MODULES


def test_a_raising_on_authored_callback_is_retried_then_recorded(_iso):
    n = []

    def cb(h):
        n.append(h)
        raise RuntimeError("kick failed")

    async def go():
        async def _cb(_note):
            cb("npc:1")
            return True
        return await rp.run_with_retry(_cb, step="cast-authoring:on-authored", owner="u", item="npc:1", backoff_retries=1, budget_s=10.0)
    out = run(go())
    assert not out.ok and len(n) > 1 and any(x[0] == "cast-authoring:on-authored" for x in _iso)
