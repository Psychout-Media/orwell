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
from tests.test_oobe_observability import post_reset_settings, rhino_is_admin  # noqa: F401  (fixtures: the live post-reset settings, an admin owner)
from tests.test_oobe_default_endpoint_fix import _seed_single_openrouter_endpoint

SEED = 41
_REAL_DEFER = RP.defer_now  # the autouse fixture below swaps it for a recorder; the end-to-end test below needs the real persisted list


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


@pytest.fixture(autouse=True)
def _no_leftover_endpoint():
    yield
    from core.database import SessionLocal, ModelEndpoint
    db = SessionLocal()
    try:
        db.query(ModelEndpoint).delete(); db.commit()
    finally:
        db.close()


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


def test_the_strict_gate_refuses_the_start_in_plain_words_and_the_retry_goes_through(post_reset_settings, rhino_is_admin, monkeypatch):
    """The player-visible side: owed slots refuse the start with a plain in-world 'the house isn't ready yet, try again' (an error result at once, not a hang), and the retry starts once the slots land."""
    import importlib
    monkeypatch.setenv("ORWELL_ENRICHMENT_POLICY", "strict")
    _seed_single_openrouter_endpoint(owner="pre-reset-ghost")
    monkeypatch.delenv("ORWELL_ALLOW_FLOOR_START", raising=False)
    oe = importlib.import_module("src.orwell_engine")
    ti = importlib.import_module("src.tool_implementations")
    calls = {"create": 0}

    async def fake_create(*a, **k):
        calls["create"] += 1
        return {"started": True, "house": [], "portraitPrompts": []}

    async def fake_state(*a, **k):
        return {"started": False}

    async def fake_pre_seed(*a, **k):
        return {"warmed": True, "seed": SEED, "house": ROSTER, "portraitPrompts": []}

    async def fake_run_genesis(*a, **k):
        return {"committed": 5}
    monkeypatch.setattr(oe, "create_character", fake_create)
    monkeypatch.setattr(oe, "get_game_state", fake_state)
    monkeypatch.setattr(oe, "pre_seed_cast", fake_pre_seed)
    monkeypatch.setattr(G, "run_genesis", fake_run_genesis)

    async def fake_restart_warm(*a, **k):
        return {"restarted": True}   # the shared refusal wrapper restarts the cast warm and adds the way back in
    monkeypatch.setattr(importlib.import_module("src.orwell_prewarm"), "restart_warm", fake_restart_warm)
    monkeypatch.setattr(importlib.import_module("src.orwell_cast_identity"), "kickoff_identity", lambda *a, **k: None)
    monkeypatch.setattr(importlib.import_module("src.orwell_zeitgeist"), "kickoff_capture", lambda *a, **k: None)
    monkeypatch.setattr(importlib.import_module("src.orwell_cast_identity"), "applied_for", lambda *a, **k: True)  # the identity belt is not under test
    G.reset_state("rhino")
    G._OWED["rhino"] = {"seed": SEED, "ids": ["npc:3"]}
    still_down = [True]

    async def redo(owner):
        if still_down[0]:
            return False
        G._OWED.pop("rhino", None)
        return True
    monkeypatch.setattr(G, "redo_owed_slots", redo)
    res = _run(asyncio.wait_for(ti.do_create_character('{"playerName":"P"}', owner="rhino"), timeout=30))
    assert res.get("exit_code") == 1 and calls["create"] == 0                 # refused at once, the engine did not start on a floor slot
    err = res.get("error", "")
    assert "isn't ready yet" in err and "try again" in err and "createCharacter again" in err   # plain, in-world, with the retry path (added once, by the shared refusal wrapper once the cast warm restarts)
    assert not re.search(r"strict|provider|402|credit|retry list", err, re.I)  # no jargon to the player
    still_down[0] = False                                                      # the provider is back: the retry goes through
    res2 = _run(ti.do_create_character('{"playerName":"P"}', owner="rhino"))
    assert res2.get("exit_code") == 0 and calls["create"] == 1


def test_after_a_restart_the_debt_is_read_back_from_the_retry_list_and_a_settled_slot_closes_its_item(monkeypatch, tmp_path):
    items = {}
    monkeypatch.setattr(RP, "defer_now", lambda step, why, **kw: items.__setitem__(kw["item"], kw["kind"]) or True)
    monkeypatch.setattr(RP, "resolve", lambda kind, owner, item: items.pop(item, None) is not None)
    monkeypatch.setattr(RP, "open_faults", lambda now=None: [{"kind": k, "owner": "u", "item": i} for i, k in items.items()])
    down = [1]
    m = _model(down); w = Writes(); _install(monkeypatch, m, w)
    _run(G._run_genesis_once(ROSTER, SEED, "u", write=w))
    assert list(items) == [f"{SEED}:npc:3"]
    G._OWED.clear()                                                           # a restart: process memory is gone
    assert G.slots_owed("u") == ["npc:3"]                                     # the gate still knows what is owed
    down.clear()
    assert _run(G.redo_owed_slots("u")) is True
    assert items == {}                                                        # the settled slot's retry item is closed, so the worker never writes it again


def test_an_old_seasons_debt_is_dropped_not_asked_for_and_a_new_season_starts_clean(monkeypatch):
    down = [1]
    m = _model(down); w = Writes(); _install(monkeypatch, m, w)
    _run(G._run_genesis_once(ROSTER, SEED, "u", write=w))
    import src.orwell_engine as E

    async def other_cast(seed=None, user=None):
        return {"warmed": True, "house": ROSTER, "seed": SEED + 1}
    monkeypatch.setattr(E, "pre_seed_cast", other_cast)
    calls = sum(m.calls.values())
    assert _run(G.redo_owed_slots("u")) is True and G.slots_owed("u") == [] and sum(m.calls.values()) == calls
    G._OWED["u"] = {"seed": SEED, "ids": ["npc:3"]}
    G.reset_state("u")
    assert G.slots_owed("u") == []                                            # a new-season reset clears the debt


def test_an_answer_that_is_only_an_id_is_not_an_authored_slot(monkeypatch):
    def plan(hid, n):
        return {"id": hid} if hid == "npc:3" else _npc(hid, idx(hid))
    m = Model(plan); w = Writes(); _install(monkeypatch, m, w)
    _run(G._run_genesis_once(ROSTER, SEED, "u", write=w))
    assert G.slots_owed("u") == ["npc:3"]


def test_a_slot_owed_when_the_game_starts_is_dropped_from_the_retry_list_without_authoring_into_the_running_game(monkeypatch, tmp_path):
    """ORW-1655: the worker's drop after the game has started, end to end through the real retry list: the slot is listed, the game starts, one worker pass drops the entry, the model is not asked and
    nothing is written into the running game, and a second pass finds nothing (no loop)."""
    monkeypatch.setattr(RP, "RETRY_LIST_PATH", tmp_path / "list.json")
    monkeypatch.setattr(RP, "defer_now", _REAL_DEFER)
    m = _model([1]); w = Writes(); _install(monkeypatch, m, w)
    _run(G._run_genesis_once(ROSTER, SEED, "u", write=w))
    listed = [f for f in RP.open_faults() if f["kind"] == G.SLOT_KIND]
    assert [f["item"] for f in listed] == [f"{SEED}:npc:3"], "positive control: the owed slot is on the persisted list"
    asked, written = sum(m.calls.values()), len(w.sent)
    import src.orwell_engine as E

    async def started(user=None, **k):
        return {"started": True}
    monkeypatch.setattr(E, "get_game_state", started)
    m.plan = lambda hid, n: _npc(hid, idx(hid))                                 # the provider is back: were the slot asked now, it would be authored into the running game
    import time
    first = _run(RP.drain_once(now=time.time() + 10 ** 6))
    assert list(first.values()) == ["dropped"]
    assert not [f for f in RP.open_faults() if f["kind"] == G.SLOT_KIND]       # the entry is gone from the list
    assert sum(m.calls.values()) == asked and len(w.sent) == written           # no model call, no write into the running game
    assert _run(RP.drain_once(now=time.time() + 2 * 10 ** 6)) == {}            # and nothing is left to loop on
