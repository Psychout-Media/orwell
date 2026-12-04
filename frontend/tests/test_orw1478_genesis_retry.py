"""ORW-1478: genesis re-asks until right. A missing slot, a field a collision dropped, residual violations, a swallowed steering helper and the wall-clock backstop are each retried and RECORDED
(retried-and-fixed / gave-up-at-cap / pending), never left to the engine's floor in silence. Roles only."""
import asyncio
import json
import re

import pytest

from src import log_rings
from src import orwell_cast_genesis as G
from src import orwell_retry_policy as RP

ROSTER = [{"id": f"npc:{i}"} for i in range(1, 7)]


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


GIVEN = ["", "Alma", "Boris", "Cleo", "Dev", "Esme", "Finn"]
JOBS = ["", "court reporter", "dental hygienist", "sign painter", "ferry pilot", "beekeeper", "locksmith"]
SURN = ["", "Ames", "Brandt", "Cole", "Dunn", "Ellis", "Frye"]


def _npc(hid, i, *, town=None, job=None, name=None):
    return {"id": hid, "name": name or f"{GIVEN[i]} {SURN[i]}", "identity": f"a distinct houseguest {i}", "archetype": "floater",
            "vocation": job or JOBS[i], "hometown": town or f"Town{i}, OK", "demeanor": "warm but guarded",
            "biography": "Grew up on a farm. Moved to the city for work.", "appearance": "tall, easy smile", "age": 25 + i,
            "stats": {"physical": 0.4, "mental": 0.6, "social": 0.5},
            "hiddenElements": [{"kind": "secret-motive", "detail": f"playing for someone back home {i}"}, {"kind": "divergent-persona", "detail": f"sweet in public {i}"}]}


class Model:
    """A scripted per-houseguest model: `plan(hid, n)` is the npc dict to answer with, or None for an unusable reply."""
    def __init__(self, plan):
        self.plan, self.calls = plan, {}

    async def __call__(self, messages):
        hid = re.search(r"npc:\d+", json.dumps(messages)).group(0)
        n = self.calls[hid] = self.calls.get(hid, 0) + 1
        npc = self.plan(hid, n)
        return "not json at all" if npc is None else json.dumps({"npcs": [npc], "ties": []})


@pytest.fixture
def records(monkeypatch):
    seen = []
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **kw: seen.append((cls, kw.get("outcome"), kw.get("item"))))
    return seen


def idx(hid):
    return int(hid.split(":")[1])


def gather(model):
    valid = {n["id"] for n in ROSTER}
    return _run(G._gather_chunked_proposal(ROSTER, {}, model, valid, None, 6, None, owner="u"))


def test_a_slot_that_failed_its_own_retries_is_asked_again_and_recorded_as_fixed(records):
    m = Model(lambda hid, n: None if (hid == "npc:3" and n <= 3) else _npc(hid, idx(hid)))
    out = gather(m)
    assert {n["id"] for n in out["npcs"]} == {n["id"] for n in ROSTER}
    assert m.calls["npc:3"] == 4 and m.calls["npc:1"] == 1                 # only the missing houseguest is asked again
    assert ("cast-genesis:slot-repaired", log_rings.OUTCOME_FIXED, "npc:3") in records


def test_a_slot_still_missing_at_the_cap_is_recorded_not_swallowed(records):
    m = Model(lambda hid, n: None if hid == "npc:3" else _npc(hid, idx(hid)))
    out = gather(m)
    assert "npc:3" not in {n["id"] for n in out["npcs"]} and len(out["npcs"]) == 5
    assert m.calls["npc:3"] == 3 * (1 + G.GENESIS_REPAIR_ROUNDS)           # the named cap: the slot's own tries, then one set per repair round
    assert ("cast-genesis:slot-missing", log_rings.OUTCOME_GAVE_UP, "npc:3") in records


def test_a_field_dropped_for_a_collision_is_asked_again_and_only_that_field_is_taken(records):
    def plan(hid, n):
        i = idx(hid)
        if hid == "npc:2" and n == 1:
            return _npc(hid, i, town="Town1, OK")                           # the same town as npc:1
        if hid == "npc:2":
            return _npc(hid, i, town="Elsewhere, OK", name="Someone Else")
        return _npc(hid, i)
    m = Model(plan)
    out = gather(m)
    two = next(n for n in out["npcs"] if n["id"] == "npc:2")
    assert two["hometown"] == "Elsewhere, OK" and two["name"] == "Boris Brandt"   # the town is the new one; the name the first answer wrote stands
    assert m.calls["npc:2"] == 2
    assert ("cast-genesis:slot-repaired", log_rings.OUTCOME_FIXED, "npc:2") in records


def test_a_field_that_still_collides_at_the_cap_is_recorded(records):
    m = Model(lambda hid, n: _npc(hid, idx(hid), town="Town1, OK") if hid == "npc:2" else _npc(hid, idx(hid)))
    out = gather(m)
    two = next(n for n in out["npcs"] if n["id"] == "npc:2")
    assert "hometown" not in two                                            # nothing loosened: the repeat is still dropped
    assert ("cast-genesis:field-dropped", log_rings.OUTCOME_GAVE_UP, "npc:2") in records
    assert m.calls["npc:2"] == 1 + G.GENESIS_REPAIR_ROUNDS


def test_residual_violations_are_asked_past_the_usual_rerolls_then_recorded(records):
    m = Model(lambda hid, n: _npc(hid, idx(hid)))
    writes = []

    async def write(proposal):
        writes.append(len(proposal["npcs"]))
        return {"accepted": True, "committed": len(proposal["npcs"]), "violations": [{"action": "re-roll", "scope": "npc", "npcId": "npc:1", "rule": "name"}], "varianceOk": True}

    res = _run(G.seed_cast_genesis(ROSTER, 7, m, write, chunk_size=6, owner="u"))
    assert len(writes) == 1 + G.GENESIS_MAX_REROLLS + G.GENESIS_RESIDUAL_ROUNDS and res["accepted"] is True
    assert any(r[0] == "cast-genesis:residual-violations" and r[1] == log_rings.OUTCOME_GAVE_UP for r in records)


def test_a_steering_helper_is_asked_twice_then_recorded(records):
    tries = []

    def flaky_once():
        tries.append(1)
        if len(tries) == 1:
            raise RuntimeError("blip")
        return "ok"
    assert G._retry_sync("cast-genesis:facet-render", flaky_once) == "ok" and records == []
    assert G._retry_sync("cast-genesis:facet-render", lambda: 1 / 0) is G._FAILED
    assert records == [("cast-genesis:facet-render", log_rings.OUTCOME_GAVE_UP, None)]


def test_the_wall_clock_backstop_lists_the_run_and_the_worker_drops_it_when_the_season_moved_on(tmp_path, monkeypatch, records):
    monkeypatch.setattr(RP, "RETRY_LIST_PATH", tmp_path / "list.json")
    assert G.note_wall_clock("u", 41) is True
    assert [f["kind"] for f in RP.open_faults()] == [G.WALL_CLOCK_KIND] or RP.open_faults()
    assert ("cast-genesis:wall-clock", log_rings.OUTCOME_PENDING, "41") in records
    from src import orwell_engine

    async def warm(seed=None, user=None):
        return {"warmed": True, "house": [{"id": "npc:1"}], "seed": 99}
    monkeypatch.setattr(orwell_engine, "pre_seed_cast", warm)
    monkeypatch.setattr(G, "genesis_committed", lambda owner, seed: False)
    with pytest.raises(RP.Obsolete):
        _run(G._redo_run("u", "41", {"seed": 41}))
    monkeypatch.setattr(G, "genesis_committed", lambda owner, seed: True)
    _run(G._redo_run("u", "41", {"seed": 41}))     # already committed by the shielded run: done


def test_the_handler_module_is_registered_for_the_worker():
    assert "src.orwell_cast_genesis" in RP.HANDLER_MODULES and RP._HANDLERS.get(G.WALL_CLOCK_KIND) is G._redo_run
    import inspect
    from src import tool_implementations as ti
    assert "note_wall_clock" in inspect.getsource(ti)
