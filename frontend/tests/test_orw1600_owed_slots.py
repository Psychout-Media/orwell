"""ORW-1600: a cast slot the provider failed (credit or rate limit) is OWED, not floored for the season. The cast still commits with the slots that landed; the failed ones are put on the persisted
retry list and asked again (only those) once the provider works; while the provider is down nothing is called. Roles only."""
import asyncio
import json
import re

import pytest

from src import orwell_cast_genesis as G
from src import orwell_retry_policy as RP
from src import orwell_provider_credit
from tests.test_orw1478_genesis_retry import ROSTER, _npc, idx, Model

SEED = 41


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    G._OWED.clear(); G._UNAUTHORED.clear(); G._COMMITTED.clear()
    G._IN_FLIGHT.clear() if hasattr(G, "_IN_FLIGHT") else None
    deferred = []
    monkeypatch.setattr(RP, "defer_now", lambda step, why, **kw: deferred.append((step, kw.get("kind"), kw.get("item"))) or True)
    monkeypatch.setattr(orwell_provider_credit, "any_blocked", lambda cls: False)
    yield deferred


class Writes:
    def __init__(self): self.sent = []
    async def __call__(self, proposal):
        self.sent.append(sorted(n["id"] for n in proposal["npcs"]))
        return {"accepted": True, "committed": len(proposal["npcs"]), "violations": [], "varianceOk": True}


def _model(down):
    """npc:3 gets no answer while `down` has an entry; every other slot answers."""
    return Model(lambda hid, n: None if (hid == "npc:3" and down) else _npc(hid, idx(hid)))


def _install(monkeypatch, model, writes):
    async def llm(owner):
        return model
    monkeypatch.setattr(G, "_resolve_llm_fn", llm)
    import src.orwell_engine as E
    async def warm(seed=None, user=None):
        return {"warmed": True, "house": ROSTER, "seed": SEED}
    monkeypatch.setattr(E, "pre_seed_cast", warm)
    monkeypatch.setattr(G, "_make_write", lambda owner: writes)


def test_some_slots_fail_then_recover_only_those_are_asked_again(monkeypatch, clean):
    down = [1]
    m = _model(down); w = Writes(); _install(monkeypatch, m, w)
    res = _run(G._run_genesis_once(ROSTER, SEED, "u", write=w))
    assert res["accepted"] and res["committed"] == 5                         # the player still gets a cast: the five that landed
    assert G.slots_owed("u") == ["npc:3"]                                    # the failed one is owed, not forgotten
    assert ("cast-genesis:slot-floored", G.SLOT_KIND, f"{SEED}:npc:3") in clean   # and on the persisted retry list
    down.clear()                                                             # the provider recovers
    before = dict(m.calls)
    assert _run(G.redo_owed_slots("u")) is True
    assert w.sent[-1] == ["npc:3"]                                           # only the owed slot is written
    assert all(m.calls[k] == before[k] for k in before if k != "npc:3")      # nobody else is asked again
    assert G.slots_owed("u") == []


def test_while_the_provider_is_down_nothing_is_called_and_the_slot_stays_owed(monkeypatch):
    down = [1]
    m = _model(down); w = Writes(); _install(monkeypatch, m, w)
    _run(G._run_genesis_once(ROSTER, SEED, "u", write=w))
    monkeypatch.setattr(orwell_provider_credit, "any_blocked", lambda cls: True)
    calls = sum(m.calls.values()); writes = len(w.sent)
    assert _run(G.redo_owed_slots("u")) is False
    assert sum(m.calls.values()) == calls and len(w.sent) == writes and G.slots_owed("u") == ["npc:3"]


def test_every_slot_failing_commits_nothing_and_latches_the_strict_gate(monkeypatch):
    m = Model(lambda hid, n: None); w = Writes(); _install(monkeypatch, m, w)
    monkeypatch.setattr("src.enrichment_policy.is_strict", lambda: True)
    res = _run(G._run_genesis_once(ROSTER, SEED, "u", write=w))
    assert not res.get("accepted") and w.sent == []
    assert G.strict_failed("u") is True and G.slots_owed("u") == []         # the all-fail case is the whole-run failure path, retried by the next attempt


def test_a_refused_write_leaves_the_slot_owed(monkeypatch):
    down = [1]
    m = _model(down); w = Writes(); _install(monkeypatch, m, w)
    _run(G._run_genesis_once(ROSTER, SEED, "u", write=w))
    down.clear()

    async def refuse(proposal):
        return {"accepted": False, "committed": 0, "violations": [], "varianceOk": True, "reason": "a season is already running"}
    monkeypatch.setattr(G, "_make_write", lambda owner: refuse)
    assert _run(G.redo_owed_slots("u")) is False and G.slots_owed("u") == ["npc:3"]
