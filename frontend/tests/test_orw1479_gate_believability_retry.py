"""ORW-1479 - the cast gate and believability checks retry and are recorded: a believability fault goes on the persisted retry list (substitute in place, retry pending) and the worker's
redo closes it; the gate's non-blocking codes and the realism-table swallows are no longer silent. Fakes only: no model, no network."""
import asyncio

import pytest

from src import log_rings
from src import orwell_cast_believability as bel
from src import orwell_cast_gate as gate
from src import orwell_retry_policy as rp


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    monkeypatch.setattr(rp, "RETRY_LIST_PATH", tmp_path / "orwell_retry_list.json")
    gate._REALISM_FAULTS_SEEN.clear()
    seen = []
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **kw: seen.append((cls, str(exc), kw)))
    return seen


def listed(kind):
    return [v for v in rp._load().values() if v["kind"] == kind]


CARDS = [{"id": f"npc:{i}", "presentation": f"fam{i}", "physicalCharacteristics": {}} for i in range(3)]


def test_a_judge_that_keeps_failing_lists_the_pass_as_retry_pending(_iso):
    async def llm(m):
        raise RuntimeError("down")
    run(bel.decide_flags(CARDS, set(), llm, user="u", stats={}))
    assert [v["item"] for v in listed(bel.KIND)] == [bel.ITEM]
    assert any(x[2].get("outcome") == log_rings.OUTCOME_PENDING for x in _iso)  # an open fault, never "auto-corrected"


def test_the_redo_raises_instead_of_using_the_substitute():
    async def llm(m):
        raise RuntimeError("down")
    with pytest.raises(rp.RetryFailure):
        run(bel.decide_flags(CARDS, set(), llm, user="u", stats={}, redo=True))


def test_a_refused_style_family_write_is_listed_not_silent(monkeypatch, _iso):
    async def llm(m):
        return "{}"
    monkeypatch.setattr(bel, "parse_verdict", lambda t, ids, c: {"npc:0": {"reason": "odd", "pick": None}})
    from src import orwell_cast_realism as R
    monkeypatch.setattr(R, "repick_look", lambda card, held: "other-family")
    writes = []

    async def write(p):
        writes.append(p)
        return {"accepted": False}

    async def look(h, f):
        return {"accepted": True}
    run(bel.believability_pass(CARDS, {"fam0", "fam1", "fam2"}, llm, write, look, user="u", stats={}))
    assert listed(bel.KIND) and any(x[0] == "cast-believability:write-refused" for x in _iso)


def test_a_flag_over_the_cap_is_queued(monkeypatch, _iso):
    async def llm(m):
        return "{}"
    flags = {c["id"]: {"reason": "x", "pick": None} for c in CARDS}
    monkeypatch.setattr(bel, "parse_verdict", lambda t, ids, c: flags)

    async def write(p):
        return {"accepted": False}

    async def look(h, f):
        return {"accepted": True}
    run(bel.believability_pass(CARDS, set(), llm, write, look, user="u", stats={}))
    assert any(x[0] == "cast-believability:capped" for x in _iso) and listed(bel.KIND)


def test_a_revert_write_that_fails_is_retried_then_recorded(_iso):
    calls = []

    async def write(p):
        calls.append(1)
        raise RuntimeError("engine down")
    run(bel._revert_family(write, "npc:0", "fam0", "u"))
    assert len(calls) > 1  # tried again
    assert any(x[0] == "cast-believability:revert-failed" for x in _iso)


def test_a_card_with_no_other_family_is_recorded_as_gave_up_never_corrected(monkeypatch, _iso):
    async def llm(m):
        return "{}"
    monkeypatch.setattr(bel, "parse_verdict", lambda t, ids, c: {"npc:0": {"reason": "odd", "pick": None}})
    from src import orwell_cast_realism as R
    monkeypatch.setattr(R, "repick_look", lambda card, held: None)

    async def w(*a):
        return {"accepted": True}
    run(bel.believability_pass(CARDS, set(), llm, w, w, user="u", stats={}))
    hit = [x for x in _iso if x[0] == "cast-believability:no-alternative"]
    assert hit and hit[0][2]["outcome"] == log_rings.OUTCOME_GAVE_UP


def test_the_believability_kind_has_a_handler_and_the_module_is_loaded_by_the_worker():
    assert "src.orwell_cast_believability" in rp.HANDLER_MODULES
    import importlib
    importlib.reload(bel)  # an earlier test may have swapped the handler table; the module registers on import
    assert rp._HANDLERS.get(bel.KIND) is bel._redo_pass


def test_realism_table_failures_are_retried_once_then_recorded_once(_iso):
    n = []

    def boom():
        n.append(1)
        raise ValueError("table")
    assert gate._realism("tag_card", boom, {}) == {} and len(n) == 2
    gate._realism("tag_card", boom, {})
    assert len([x for x in _iso if x[0] == "cast-gate:realism-table:tag_card"]) == 1  # once per site, as an open (gave-up) fault
    assert _iso[0][2]["outcome"] == log_rings.OUTCOME_GAVE_UP


def test_a_realism_call_that_works_the_second_time_is_not_a_fault(_iso):
    n = []

    def flaky():
        n.append(1)
        if len(n) == 1:
            raise ValueError("blip")
        return ["ok"]
    assert gate._realism("x", flaky, []) == ["ok"] and not _iso


def test_soft_codes_handler_closes_when_the_codes_are_gone_and_fails_while_they_remain(monkeypatch):
    from src import orwell_cast_authoring as A
    import routes.orwell_routes as rr

    async def cast(owner):
        return {"started": True, "house": []}
    monkeypatch.setattr(A, "pipeline_cast_for", cast)
    monkeypatch.setattr(rr, "roster_cards", lambda state, owner: [{"id": "npc:0"}])
    monkeypatch.setattr(gate, "card_codes", lambda p, n, c, r: ["story-thin"])
    with pytest.raises(rp.RetryFailure):
        run(gate._redo_soft_codes("u", "npc:0", {"codes": ["story-thin"]}))
    monkeypatch.setattr(gate, "card_codes", lambda p, n, c, r: [])
    run(gate._redo_soft_codes("u", "npc:0", {"codes": ["story-thin"]}))


def test_the_pass_redo_ends_obsolete_when_no_game_runs(monkeypatch):
    from src import orwell_cast_authoring as A

    async def cast(owner):
        return {"started": False}
    monkeypatch.setattr(A, "pipeline_cast_for", cast)
    with pytest.raises(rp.Obsolete):
        run(bel._redo_pass("u", bel.ITEM, {}))
