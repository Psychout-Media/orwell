"""ORW-1470 / ORW-1457 (Kevin 12-04: "If something fails it doesn't fail and avoid. It must fail and retry."): the cast-level fit audit no longer ends
on "the original look stands". The audit call is retried through the shared policy, and a pass that did not finish (the audit still failing, a
planned rewrite that did not land, cards past the job limit) keeps the looks as written only in place while the persisted retry list runs the pass
again over the live cast. Fakes only: no model, no network, no engine."""
import json

import pytest

from conftest import _run  # noqa: E402
from src import log_rings
from src import orwell_cast_authoring as ca
from src import orwell_retry_policy as rp

_PC = {"heightBuild": "tall and lean", "skinTone": "tan", "hair": "short brown hair, cropped close", "facialFeatures": "a square jaw",
       "distinguishingMark": "none notable", "ageLook": "youthful", "style": "a plain grey sweatshirt and jeans",
       "wardrobe": ["grey crewneck sweatshirt", "dark straight-leg jeans", "white canvas sneakers"],
       "onCamera": "arms folded, eyes on the camera, a small wry smile."}
_SIG_OK = json.dumps({"lookSignature": "a thin silver chain necklace worn every day"})
_CLEAN = json.dumps({"misfits": []})


@pytest.fixture(autouse=True)
def _own_retry_list(tmp_path, monkeypatch):
    monkeypatch.setattr(rp, "RETRY_LIST_PATH", tmp_path / "retry_list.json")  # one list per test, so parallel workers never share it


_SIGS = {1: "a close buzz cut kept short", 2: "short hair cropped close at the sides"}  # the ORW-1457 cast: a chain-necklace reply lands for a third card


def _card(i, sig="default"):
    sig = _SIGS.get(i, "a close buzz cut kept short") if sig == "default" else sig
    pc = dict(_PC)
    if sig:
        pc["lookSignature"] = sig
    return {"id": f"npc:{i}", "age": 30, "presentation": "everyday casual", "vocation": "office manager", "physicalCharacteristics": pc}


def _audit(cards, replies, monkeypatch, *, accept=True, limit=6, report=None):
    seen, writes, asks = [], {}, []
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **kw: seen.append((cls, str(exc), kw)))

    async def llm_fn(messages):
        asks.append(messages)
        r = replies.pop(0) if replies else _CLEAN
        if isinstance(r, Exception):
            raise r
        return r

    async def write(hid, new):
        writes[hid] = new
        return {"accepted": accept}
    done = _run(ca.fit_audit_pass(cards, llm_fn, write, limit=limit, owner="u", report=report))
    return done, writes, seen, asks


def _listed():
    return [f for f in rp.open_faults() if f["kind"] == ca.FIT_KIND]


def test_an_audit_call_that_raises_is_tried_again_and_the_pass_finishes(monkeypatch):
    rep = {}
    done, writes, seen, asks = _audit([_card(1), _card(2)], [RuntimeError("provider blip"), _CLEAN], monkeypatch, report=rep)
    assert len(asks) == 2 and rep["audit_ok"] is True and not _listed()
    assert [s[2]["outcome"] for s in seen if s[0] == "cast-authoring:fit-audit-call"] == [log_rings.OUTCOME_FIXED]
    assert "rejected (raised:runtimeerror)" in asks[1][-1]["content"]  # the retry names what went wrong


def test_an_audit_that_never_answers_puts_the_cast_on_the_retry_list(monkeypatch):
    rep = {}
    _audit([_card(1), _card(2)], ["not json"] * 10, monkeypatch, report=rep)
    assert rep["audit_ok"] is False
    (item,) = _listed()
    assert item["item"] == ca.FIT_ITEM and item["owner"] == "u" and item["status"] == "pending"


def test_a_planned_rewrite_that_does_not_land_is_owed_not_dropped(monkeypatch):
    rep = {}
    cards = [_card(1), _card(2), _card(3, sig=None)]  # npc:3 has no signature: a rewrite is planned
    _audit(cards, [_CLEAN, json.dumps({})], monkeypatch, report=rep)  # the rewrite reply carries nothing usable
    assert rep["owed"] == ["npc:3"]
    (item,) = _listed()
    assert rp._load()[next(iter(rp._load()))]["payload"] == {"cards": ["npc:3"]}  # ids only
    assert item["reason"] == "rewrites-owed"


def test_a_refused_write_is_owed(monkeypatch):
    rep = {}
    _audit([_card(1), _card(2), _card(3, sig=None)], [_CLEAN, _SIG_OK], monkeypatch, accept=False, report=rep)
    assert rep["owed"] == ["npc:3"] and len(_listed()) == 1


def test_cards_past_the_limit_are_owed_instead_of_dropped(monkeypatch):
    rep = {}
    cards = [_card(1, None), _card(2, None), _card(3, None)]
    _audit(cards, [_CLEAN, _SIG_OK, _SIG_OK], monkeypatch, limit=1, report=rep)
    assert rep["rewritten"] == ["npc:1"] and rep["overflow"] == ["npc:2", "npc:3"]
    assert len(_listed()) == 1


def test_a_finished_pass_lists_nothing(monkeypatch):
    rep = {}
    done, writes, seen, _ = _audit([_card(1), _card(2), _card(3, sig=None)], [_CLEAN, _SIG_OK], monkeypatch, report=rep)
    assert done == 1 and rep["owed"] == [] and not _listed() and not [s for s in seen if s[2].get("outcome") == log_rings.OUTCOME_PENDING]


# -- the retry-list handler -----------------------------------------------------------------------------------------------

def _handler_env(monkeypatch, replies, *, house=None, accept=True):
    out = {"look": [], "reshoot": []}

    async def cast_for(owner):
        return {"started": True, "house": house if house is not None else [_card(1), _card(2), _card(3, None)]}

    async def resolve(owner, **k):
        async def llm(messages):
            return replies.pop(0) if replies else _CLEAN
        return llm

    async def look(hid, fields, user=None):
        out["look"].append((hid, fields))
        return {"accepted": accept}
    from src import orwell_engine, orwell_portraits
    monkeypatch.setattr(ca, "pipeline_cast_for", cast_for)
    monkeypatch.setattr(ca, "resolve_authoring_llm_fn", resolve)
    monkeypatch.setattr(orwell_engine, "record_look_extras", look)
    monkeypatch.setattr(orwell_portraits, "kickoff_authored_reshoot", lambda hid, owner: out["reshoot"].append(hid))
    return out


def test_the_handler_runs_the_pass_again_and_reshoots_what_it_rewrote(monkeypatch):
    out = _handler_env(monkeypatch, [_CLEAN, _SIG_OK])
    _run(ca._redo_fit_audit("u", ca.FIT_ITEM, {"cards": ["npc:3"]}))
    assert [h for h, _ in out["look"]] == ["npc:3"] and out["reshoot"] == ["npc:3"]
    assert not _listed()  # the handler itself never lists (the worker owns the item)


def test_the_handler_fails_while_a_rewrite_is_still_owed(monkeypatch):
    _handler_env(monkeypatch, [_CLEAN, json.dumps({})])
    with pytest.raises(rp.RetryFailure):
        _run(ca._redo_fit_audit("u", ca.FIT_ITEM, {"cards": ["npc:3"]}))


def test_the_handler_drops_an_item_with_no_cast(monkeypatch):
    _handler_env(monkeypatch, [], house=[])
    with pytest.raises(rp.Obsolete):
        _run(ca._redo_fit_audit("u", ca.FIT_ITEM, {}))


def test_the_worker_closes_the_item_once_the_pass_finishes(monkeypatch):
    _handler_env(monkeypatch, [_CLEAN, _SIG_OK])
    seen = []
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **kw: seen.append((cls, kw)))
    rp.enqueue(ca.FIT_KIND, "u", ca.FIT_ITEM, payload={"cards": ["npc:3"]}, delay_s=0)
    res = _run(rp.drain_once())
    assert list(res.values()) == ["fixed"] and not _listed()
    assert [kw.get("outcome") for c, kw in seen if c == ca.FIT_KIND] == [log_rings.OUTCOME_FIXED]
