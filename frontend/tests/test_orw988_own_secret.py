"""ORW-988: the player's confidence about themself reaches the engine as the closed `ownSecret: true`, from the model's own record and from the scene belt's staged fold."""
import asyncio
import inspect
import json

from src import agent_loop, fold_ledger, orwell_engine, tool_implementations, tool_schemas
from src.belt_state_persist import _valid_fold_entry


def _sent(monkeypatch, **kwargs):
    seen = []

    async def fake_call(tool, args=None, **_):
        seen.append((tool, args or {}))
        return {}

    name = next(n for n in ("_call", "call_tool", "_player_call") if hasattr(orwell_engine, n))
    monkeypatch.setattr(orwell_engine, name, fake_call)
    asyncio.run(orwell_engine.record_interaction("a scene", with_ids=["npc:1"], **kwargs))
    return seen[-1][1]


def test_only_true_crosses(monkeypatch):
    assert _sent(monkeypatch, own_secret=True)["ownSecret"] is True
    assert "ownSecret" not in _sent(monkeypatch)


def test_the_models_record_forwards_it(monkeypatch):
    seen = []

    async def fake(text, **kwargs):
        seen.append(kwargs)
        return {}

    monkeypatch.setattr(orwell_engine, "record_interaction", fake)
    for raw in (True, "yes"):
        asyncio.run(tool_implementations.do_record_interaction(json.dumps({"content": "c", "withIds": ["npc:1"], "ownSecret": raw})))
    assert seen[0]["own_secret"] is True and "own_secret" not in seen[1]


def test_the_belt_asks_for_it_and_the_staged_fold_keeps_it():
    src = inspect.getsource(agent_loop)
    assert '"ownSecret":true,' in src and 'obj.get("ownSecret") is True' in src
    entry = fold_ledger._make_entry(content="c", with_ids=["npc:1"], kind="bonding", consequence=None, felt_minutes=None, idempotency_key="k", own_secret=True)
    assert entry["own_secret"] is True and _valid_fold_entry(entry)
    assert "own_secret" not in fold_ledger._make_entry(content="c", with_ids=["npc:1"], kind="bonding", consequence=None, felt_minutes=None, idempotency_key="k")
    names = [t["function"]["name"] for t in tool_schemas.FUNCTION_TOOL_SCHEMAS if "ownSecret" in t["function"]["parameters"].get("properties", {})]
    assert names == ["recordInteraction"]
