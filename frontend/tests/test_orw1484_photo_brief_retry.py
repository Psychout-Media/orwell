"""ORW-1484: a photo-brief step that ends on the engine's floor is listed on the persisted retry list (not just logged), and the worker authors the missing briefs again. Roles only."""
import asyncio

import pytest

from src import log_rings
from src import orwell_photo_brief as PB
from src import orwell_retry_policy as RP


def _run(c):
    return asyncio.get_event_loop().run_until_complete(c)


@pytest.fixture
def listing(monkeypatch, tmp_path):
    monkeypatch.setattr(RP, "RETRY_LIST_PATH", tmp_path / "list.json")
    return lambda: [f for f in RP.open_faults() if f["kind"] == PB.BRIEF_KIND]


def test_a_cast_with_no_model_is_listed_and_shot_on_the_engine_prompt(listing):
    cards = [{"id": f"npc:{i}", "name": f"Role{i}"} for i in range(4)]
    prompts = [{"houseguestId": c["id"], "prompt": "engine prompt"} for c in cards]

    async def no_model(*a, **k):
        return None
    import src.orwell_cast_authoring as A
    orig = A.resolve_authoring_llm_fn
    A.resolve_authoring_llm_fn = no_model
    try:
        out = _run(PB.apply_briefs(prompts, "u1484", cards=cards))
    finally:
        A.resolve_authoring_llm_fn = orig
    assert [e["prompt"] for e in out] == ["engine prompt"] * 4
    assert listing()


def test_an_outer_failure_lists_the_cast(listing, monkeypatch):
    async def boom(user):
        raise RuntimeError("engine down")
    monkeypatch.setattr(PB, "_roster_cards", boom)
    out = _run(PB.apply_briefs([{"houseguestId": "npc:1", "prompt": "p"}], "u1484"))
    assert out[0]["prompt"] == "p" and listing()


def test_a_failed_setting_read_is_recorded_not_silent(monkeypatch):
    seen = []
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **kw: seen.append((cls, kw.get("outcome"))))
    import src.settings as S
    monkeypatch.setattr(S, "get_user_setting", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("read")))
    assert PB.brief_enabled("u1484") is False
    assert ("photo-brief:setting-read", "gave-up-at-cap") in seen


def test_the_worker_closes_the_item_when_nobody_is_unbriefed(listing, monkeypatch):
    cards = [{"id": f"npc:{i}", "name": f"Role{i}"} for i in range(3)]

    async def roster(user):
        return cards
    monkeypatch.setattr(PB, "_roster_cards", roster)
    monkeypatch.setattr(PB, "_load_cache", lambda u: {c["id"]: {"sheet": PB._sheet_key(c), "brief": {"x": 1}} for c in cards})
    _run(PB._redo_briefs("u1484", "cast", {}))


def test_the_worker_with_no_model_fails_for_a_later_try(monkeypatch):
    cards = [{"id": f"npc:{i}", "name": f"Role{i}"} for i in range(3)]

    async def roster(user):
        return cards
    monkeypatch.setattr(PB, "_roster_cards", roster)
    monkeypatch.setattr(PB, "_load_cache", lambda u: {})

    async def none(*a, **k):
        return None
    import src.orwell_cast_authoring as A
    monkeypatch.setattr(A, "resolve_authoring_llm_fn", none)
    with pytest.raises(RP.RetryFailure):
        _run(PB._redo_briefs("u1484", "cast", {}))
