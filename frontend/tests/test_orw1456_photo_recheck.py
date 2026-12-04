"""ORW-1456: a cast photo whose check gave no verdict is looked at again later, never left unverified for the season.

12-04 on prod: one houseguest photo's check timed out (45 s) while fourteen other photos and checks were in flight; the photo was
kept "unverified" for the whole season, and it was the photo the player found wrong. Here the real portrait pipeline runs with the
image provider and the check faked (no network, no spend): a check that gives no verdict leaves the facts it would have used with the
photo; the upgrader's re-check looks again once no cast generation runs, with a growing wait, until the check answers; a late failure
gets the one re-shoot the season allows if the timeout cost the photo that re-shoot. Invented ids and wording only.
"""
import asyncio
import importlib

import pytest

from tests.test_orw384_photo_check import _entry, _run, _store, env  # noqa: F401

P = importlib.import_module("src.orwell_portraits")
C = importlib.import_module("src.orwell_portrait_check")
U = importlib.import_module("src.orwell_portrait_upgrade")
SID = P._safe_id("npc:1")


def _looks(monkeypatch, verdicts):
    """The check answers from a script: None is a timeout (no verdict)."""
    calls = []

    async def look(png, facts, user):
        calls.append(dict(facts))
        return verdicts.pop(0) if verdicts else None
    monkeypatch.setattr(C, "check_portrait", look)
    return calls


def _entry_of():
    return P.load_manifest("u")[SID]


def _ledger():
    return P.photo_ledger("u")["npcs"].get(SID) or {}


def _soft(monkeypatch):
    seen = []
    from src import log_rings
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda kind, *a, **k: seen.append(kind))
    return seen


def test_a_timed_out_check_leaves_the_facts_for_a_later_look(env, monkeypatch):
    calls = _looks(monkeypatch, [None])
    _store()
    e = _entry_of()
    assert e["checkUnverified"] is True and "check" not in e
    rc = e["recheck"]
    assert rc["facts"] == calls[0] and rc["facts"]["age"] == 35 and rc["tries"] == 0
    assert _ledger().get("approved") is False                       # not approved: it has not been judged


def test_the_recheck_waits_its_turn_then_a_pass_approves_the_photo(env, monkeypatch):
    _looks(monkeypatch, [None])
    _store()
    calls = _looks(monkeypatch, [{"ok": True, "problems": []}])
    assert _run(P.recheck_unverified("u")) == []                     # the first wait is not over: nothing is looked at
    assert calls == []
    later = _entry_of()["recheck"]["nextAt"] + 1
    assert _run(P.recheck_unverified("u", now=later)) == [(SID, "passed")]
    e = _entry_of()
    assert "checkUnverified" not in e and "recheck" not in e
    assert e["check"] == {"ok": True, "problems": [], "reshot": False, "rechecked": True}
    assert _ledger().get("approved") is True
    assert len(env.shots) == 1                                       # a look, never an image


def test_no_verdict_again_waits_longer_and_never_gives_up(env, monkeypatch):
    _looks(monkeypatch, [None])
    _store()
    _looks(monkeypatch, [])                                          # every look times out
    t = _entry_of()["recheck"]["nextAt"]
    waits = []
    for _ in range(6):
        assert _run(P.recheck_unverified("u", now=t)) == [(SID, "no-verdict")]
        nxt = _entry_of()["recheck"]["nextAt"]
        waits.append(round(nxt - t))
        t = nxt
    assert waits == [120, 300, 600, 1800, 1800, 1800]
    assert _entry_of()["checkUnverified"] is True                    # still marked, still queued: never dropped for the season


def test_no_look_while_a_cast_generation_runs(env, monkeypatch):
    _looks(monkeypatch, [None])
    _store()
    calls = _looks(monkeypatch, [{"ok": True, "problems": []}])
    P._INFLIGHT[P._safe_user("u")] = True
    try:
        assert _run(P.recheck_unverified("u", now=10 ** 10)) == []
    finally:
        P._INFLIGHT.clear()
    assert calls == []
    assert _run(P.recheck_unverified("u", now=10 ** 10)) == [(SID, "passed")]


def test_a_late_failure_gets_the_retry_the_timeout_cost_it(env, monkeypatch):
    _looks(monkeypatch, [None])
    _store()
    _looks(monkeypatch, [{"ok": False, "problems": ["wrong-clothes"]}])
    assert _run(P.recheck_unverified("u", now=10 ** 10)) == [(SID, "retry-owed")]
    e = _entry_of()
    assert e["check"]["ok"] is False and e["check"]["problems"] == ["wrong-clothes"] and e["checkRetryOwed"] is True
    assert SID in P.check_retry_ids(P.load_manifest("u"))           # the upgrader makes the one re-shoot (the ledger still allows it)
    assert _ledger().get("approved") is False and int(_ledger().get("shots") or 0) == 1


def test_a_reshot_photo_whose_look_gave_no_verdict_is_unverified_not_failed(env, monkeypatch):
    seen = _soft(monkeypatch)
    _looks(monkeypatch, [{"ok": False, "problems": ["wrong-age"]}, None, None])   # first fails, the re-shot photo gets no verdict twice
    _store()
    assert len(env.shots) == 2
    e = _entry_of()
    assert e["checkUnverified"] is True and e["recheck"]["reshot"] is True
    assert "check" not in e                                          # it used to carry the FIRST photo's failure
    assert "portraits:check-retry-spent" not in seen                 # nothing failed: it was never judged
    _looks(monkeypatch, [{"ok": False, "problems": ["wrong-age"]}])
    assert _run(P.recheck_unverified("u", now=10 ** 10)) == [(SID, "failed")]   # the retry is spent: a recorded fail, no third image
    assert "portraits:check-retry-spent" in seen and "checkRetryOwed" not in _entry_of()
    assert SID not in P.check_retry_ids(P.load_manifest("u"))
    assert len(env.shots) == 2


def test_a_photo_replaced_meanwhile_keeps_its_own_record(env, monkeypatch):
    _looks(monkeypatch, [None])
    _store()

    async def look(png, facts, user):
        m = P.load_manifest("u")
        m[SID] = {**m[SID], "file": "other.png"}
        m[SID].pop("recheck", None)
        P._save_manifest("u", m)
        return {"ok": False, "problems": ["wrong-age"]}
    monkeypatch.setattr(C, "check_portrait", look)
    assert _run(P.recheck_unverified("u", now=10 ** 10)) == []
    assert "check" not in _entry_of()


def test_the_upgrader_runs_the_recheck_every_tick(monkeypatch):
    seen = []

    async def recheck(user, now=None, limit=1):
        seen.append(user)
        return []
    monkeypatch.setattr(P, "recheck_unverified", recheck)
    monkeypatch.setattr(P, "image_gen_disabled", lambda: False)

    async def no_state(user=None):
        raise RuntimeError("engine down")
    from src import orwell_engine
    monkeypatch.setattr(orwell_engine, "get_game_state", no_state)
    assert asyncio.new_event_loop().run_until_complete(U.upgrade_tick("u")) == "idle"
    assert seen == ["u"]
