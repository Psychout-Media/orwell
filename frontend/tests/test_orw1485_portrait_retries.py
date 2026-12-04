"""ORW-1485 - portraits and the upgrade: a face with no photo rides the persisted retry list; budget and shown-beat records state their outcome; the upgrader names its cap. Fakes only."""
import asyncio

import pytest

from src import log_rings
from src import orwell_portrait_upgrade as U
from src import orwell_portraits as P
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
    return [v for v in rp._load().values() if v["kind"] == P.PORTRAIT_KIND]


def test_a_generation_failure_for_a_face_with_no_photo_is_listed_and_pending(monkeypatch, _iso):
    monkeypatch.setattr(P, "portrait_file", lambda u, h: None)
    P._note_generation_failure("u", "npc:1", "provider-500")
    assert [v["item"] for v in listed()] == [P._safe_id("npc:1")]
    assert _iso and _iso[0][2]["outcome"] == log_rings.OUTCOME_PENDING


def test_a_failed_upgrade_of_a_face_that_has_a_photo_is_a_record_not_a_list_item(monkeypatch, _iso):
    monkeypatch.setattr(P, "portrait_file", lambda u, h: "/x.png")
    P._note_generation_failure("u", "npc:1", "provider-500")
    assert not listed() and _iso[0][2]["corrected"] == "old-photo-kept" and _iso[0][2]["outcome"] == log_rings.OUTCOME_PENDING


def test_a_whole_run_crash_lists_every_face_of_the_run(monkeypatch):
    monkeypatch.setattr(P, "portrait_file", lambda u, h: None)
    P._run_failed("u", "portraits:generation-run-failed", RuntimeError("x"), ["npc:1", "npc:2", None])
    assert len(listed()) == 2


def test_the_redo_fixes_when_the_photo_lands_and_fails_while_it_is_missing(monkeypatch):
    from src import orwell_engine
    have = {"f": None}

    async def gs(user=None):
        return {"started": True}

    async def bf(ids, user):
        return {}
    monkeypatch.setattr(orwell_engine, "get_game_state", gs)
    monkeypatch.setattr(P, "backfill_missing", bf)
    monkeypatch.setattr(P, "image_gen_disabled", lambda: False)
    monkeypatch.setattr(P, "portrait_file", lambda u, h: have["f"])
    with pytest.raises(rp.RetryFailure):
        run(P._redo_portrait("u", "npc_1", {}))
    have["f"] = "/x.png"
    run(P._redo_portrait("u", "npc_1", {}))


def test_the_redo_ends_obsolete_when_no_game_runs(monkeypatch):
    from src import orwell_engine

    async def gs(user=None):
        return {"started": False}
    monkeypatch.setattr(orwell_engine, "get_game_state", gs)
    with pytest.raises(rp.Obsolete):
        run(P._redo_portrait("u", "npc_1", {}))


def test_the_portrait_kind_is_registered():
    import importlib
    importlib.reload(P)
    assert rp._HANDLERS.get(P.PORTRAIT_KIND) is P._redo_portrait


def test_the_upgrader_names_its_cap_and_records_gave_up_once(_iso):
    st = {"fails": {"s1": U.RETRY_CAP - 1}, "retry_at": {}, "failed": 0, "next_ok_at": 0.0, "rate_limited": False}
    U._note_failure("u", "u", "s1", st, 0.0, 0.0, RuntimeError("boom"))
    assert st["retry_at"]["s1"] == float("inf")
    assert [x[0] for x in _iso if x[0] == "portrait-upgrade:gave-up"] == ["portrait-upgrade:gave-up"]
    assert [x for x in _iso if x[0] == "portrait-upgrade:gave-up"][0][2]["outcome"] == log_rings.OUTCOME_GAVE_UP


def test_a_bookkeeping_step_is_tried_twice_then_recorded_once(_iso):
    P._BOOKKEEPING_SEEN.clear()
    n = []

    def boom():
        n.append(1)
        raise OSError("disk")
    assert P._bookkeeping("cast-epoch", boom, "u", default="d") == "d" and len(n) == 2
    P._bookkeeping("cast-epoch", boom, "u")
    hits = [x for x in _iso if x[0] == "portraits:bookkeeping:cast-epoch"]
    assert len(hits) == 1 and hits[0][2]["outcome"] == log_rings.OUTCOME_GAVE_UP


def test_a_bookkeeping_step_that_works_the_second_time_is_not_a_fault(_iso):
    P._BOOKKEEPING_SEEN.clear()
    n = []

    def flaky():
        n.append(1)
        if len(n) == 1:
            raise OSError("blip")
        return "ok"
    assert P._bookkeeping("x", flaky, "u") == "ok" and not _iso
