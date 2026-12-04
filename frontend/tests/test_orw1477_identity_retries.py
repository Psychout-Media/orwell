"""ORW-1477 - the identity stage tries again until it is right (classes I5 to I8 of the ORW-1470 audit), through the shared policy. Fakes only: no model, no network.
I5 a crashed resolver or no model; I6 the create-time belt's wall; I7 the background run and its then() hook; I8 the warm-ledger read and write."""
import asyncio
import pathlib

import pytest

from src import log_rings
from src import orwell_cast_identity as ident
from src import orwell_retry_policy as rp

_REAL_MARK_APPLIED = ident.mark_applied
CAST = [{"id": "npc:1", "name": "Role A"}, {"id": "npc:2", "name": "Role B"}]
FACETS = '{"npc:1": {"gender": "woman"}}'


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    seen = []
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **kw: seen.append((cls, str(exc), kw)))
    monkeypatch.setattr(ident, "_APPLIED", {})
    monkeypatch.setattr(ident, "mark_applied", lambda *a, **k: None)
    from src import enrichment_policy
    monkeypatch.setattr(enrichment_policy, "is_strict", lambda: True)
    monkeypatch.setattr(enrichment_policy, "record_failure", lambda *a, **k: seen.append(("strict-failure", a[2], {})))
    return seen


def test_i5_a_resolver_that_crashes_once_is_tried_again_and_fixed(monkeypatch, _env):
    calls = []

    async def resolver(owner):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("resolver crashed")

        async def llm(_m):
            return FACETS
        return llm
    monkeypatch.setattr(ident, "_resolve_llm_fn", resolver)
    monkeypatch.setattr(ident, "parse_identity_facets", lambda t, ids: {"npc:1": {"x": 1}})

    async def write(f):
        return {"accepted": True, "applied": 1}
    assert run(ident.run_identity(CAST, "u", write=write, seed=7)) == 1
    assert len(calls) == 2
    assert [k[2].get("outcome") for k in _env if k[0] == "cast-identity:run"] == [log_rings.OUTCOME_FIXED]


def test_i5_no_model_every_time_goes_on_the_retry_list_with_the_cause_and_an_open_fault(monkeypatch, _env):
    async def resolver(owner):
        return None
    listed = []
    monkeypatch.setattr(ident, "_resolve_llm_fn", resolver)
    monkeypatch.setattr(rp, "enqueue", lambda kind, owner, item, **kw: listed.append((kind, owner, item, kw.get("payload"), kw.get("reason"))) or True)
    assert run(ident.run_identity(CAST, "u", seed=7)) == 0
    assert listed == [(ident.IDENTITY_KIND, "u", "7", {"seed": 7}, "raised:nomodelresolved")]
    rec = [k for k in _env if k[0] == "cast-identity:run"]
    assert rec and rec[-1][2]["outcome"] == log_rings.OUTCOME_PENDING and rec[-1][2]["corrected"] == "engine-identity-floor"


def test_i5_a_crashed_resolver_names_its_cause_not_just_none(monkeypatch):
    async def boom(owner):
        raise ImportError("x")
    monkeypatch.setattr("src.orwell_cast_authoring._resolve_llm_fn", boom)
    with pytest.raises(ImportError):
        run(ident._resolve_llm_fn("u"))


def test_i6_the_create_time_belt_wall_lists_the_item_instead_of_cancelling_silently():
    src = (pathlib.Path(__file__).resolve().parents[1] / "src" / "tool_implementations.py").read_text()
    i = src.index("_identity_belt.ensure_identity(_roster[")
    seg = src[i:i + 1600]
    assert "except asyncio.TimeoutError" in seg and "defer_now(" in seg and "IDENTITY_KIND" in seg


def test_i7_a_then_hook_that_raises_once_is_tried_again(monkeypatch, _env):
    calls = []

    def then():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("authoring kick failed")
    run(ident._run_then(then, "u", 7))
    assert len(calls) == 2 and [k[2]["outcome"] for k in _env if k[0] == "cast-identity:then-hook"] == [log_rings.OUTCOME_FIXED]


def test_i7_a_then_hook_that_always_raises_is_recorded_not_swallowed(_env):
    def then():
        raise RuntimeError("authoring kick failed")
    run(ident._run_then(then, "u", 7))
    rec = [k for k in _env if k[0] == "cast-identity:then-hook"]
    assert rec and "nothing will try again" in rec[-1][1]


def test_i7_a_background_run_that_raises_is_listed(monkeypatch, _env):
    async def boom(*a, **k):
        raise RuntimeError("unwrapped seam")
    listed = []
    monkeypatch.setattr(ident, "run_identity", boom)
    monkeypatch.setattr(rp, "enqueue", lambda kind, owner, item, **kw: listed.append((kind, item)) or True)
    called = []

    async def go():
        ident.kickoff_identity(CAST, "u", then=lambda: called.append(1), seed=7)
        await asyncio.sleep(0.05)
    run(go())
    assert listed == [(ident.IDENTITY_KIND, "7")] and called == [1]


def test_i8_a_failed_warm_ledger_write_is_recorded_and_listed(monkeypatch, _env):
    from src import orwell_warm_ledger as wl

    def boom(*a, **k):
        raise OSError("disk")
    monkeypatch.setattr(ident, "mark_applied", _REAL_MARK_APPLIED)  # the autouse stub replaced it: restore the real one for this test
    monkeypatch.setattr(wl, "mark_step", boom)
    listed = []
    monkeypatch.setattr(rp, "enqueue", lambda kind, owner, item, **kw: listed.append((kind, item)) or True)
    ident.mark_applied("u", 7)
    assert listed == [(ident.LEDGER_KIND, "7")]
    assert [k[0] for k in _env] == ["cast-identity:warm-ledger-write"]


def test_i8_a_failed_warm_ledger_read_is_recorded(monkeypatch, _env):
    from src import orwell_warm_ledger as wl

    def boom(*a, **k):
        raise OSError("disk")
    monkeypatch.setattr(wl, "step_done", boom)
    assert ident.applied_for("u", 7) is False
    assert [k[0] for k in _env] == ["cast-identity:warm-ledger-read"]


def test_the_retry_list_handlers_are_registered_and_the_worker_imports_the_module():
    assert rp._HANDLERS[ident.IDENTITY_KIND] is ident._redo_identity and rp._HANDLERS[ident.LEDGER_KIND] is ident._redo_ledger_mark
    assert "src.orwell_cast_identity" in rp.HANDLER_MODULES


def test_the_handler_applies_the_cast_and_stops_when_no_game_runs(monkeypatch):
    from src import orwell_engine
    state = {"started": False}

    async def gs(user=None):
        return state

    async def pre(seed=None, user=None):
        return {"house": CAST}
    monkeypatch.setattr(orwell_engine, "get_game_state", gs)
    monkeypatch.setattr(orwell_engine, "pre_seed_cast", pre)
    with pytest.raises(rp.Obsolete):
        run(ident._redo_identity("u", "7", {"seed": 7}))
    state["started"] = True

    async def once(cast, owner, *, write, seed):
        return 0
    monkeypatch.setattr(ident, "_identity_once", once)
    with pytest.raises(rp.RetryFailure):
        run(ident._redo_identity("u", "7", {"seed": 7}))

    async def ok(cast, owner, *, write, seed):
        return 2
    monkeypatch.setattr(ident, "_identity_once", ok)
    run(ident._redo_identity("u", "7", {"seed": 7}))
