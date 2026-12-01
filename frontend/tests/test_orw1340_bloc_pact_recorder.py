"""0212 / ORW-1340: a vote pact put to the room ("let's all vote out X this week") reaches the engine from the model-driven recordInteraction tool. Only the target id and WHO proposed it cross; no number,
no roster, no free text. The engine decides who agrees and who keeps it. Roles only."""
import asyncio
import importlib
import json

al = importlib.import_module("src.agent_loop")
oe = importlib.import_module("src.orwell_engine")
ti = importlib.import_module("src.tool_implementations")
ts = importlib.import_module("src.tool_schemas")


def test_validate_pact_target_and_in_scene_proposer_only():
    v = al._validate_pact
    assert v({"target": "npc:3"}, ["npc:1"]) == {"target": "npc:3"}
    assert v({"target": "npc:3", "by": "player"}, ["npc:1"]) == {"target": "npc:3"}
    assert v({"target": "player", "by": "npc:1"}, ["npc:1"]) == {"target": "player", "from": "npc:1"}
    assert v({"target": "npc:3", "by": "npc:1", "members": ["npc:2"], "keep": 0.9}, ["npc:1"]) == {"target": "npc:3", "from": "npc:1"}
    assert v({"target": "npc:3", "by": "npc:9"}, ["npc:1"]) is None  # an off-scene proposer is dropped
    assert v({"target": "npc:1", "by": "npc:1"}, ["npc:1"]) is None  # nobody proposes their own eviction
    assert v({"target": "Dana"}, ["npc:1"]) is None and v({}, ["npc:1"]) is None and v("npc:3", ["npc:1"]) is None


def test_wrapper_forwards_only_wellformed_pact(monkeypatch):
    seen = []

    async def fake_call(name, args=None, user=None, timeout=None):
        seen.append(args)
        return {"eventId": "e"}

    monkeypatch.setattr(oe, "_call", fake_call)
    asyncio.run(oe.record_interaction("c", with_ids=["npc:1"], pact={"target": "npc:3", "from": "npc:1", "members": ["npc:2"]}))
    asyncio.run(oe.record_interaction("c", with_ids=["npc:1"], pact={"from": "npc:1"}))
    asyncio.run(oe.record_interaction("c", with_ids=["npc:1"]))
    assert seen[0]["pact"] == {"target": "npc:3", "from": "npc:1"}
    assert "pact" not in seen[1] and "pact" not in seen[2]


def test_model_driven_tool_forwards_the_pact(monkeypatch):
    seen = []

    async def fake_ri(text, **kw):
        seen.append(kw)
        return {"eventId": "e"}

    monkeypatch.setattr(oe, "record_interaction", fake_ri)
    r = asyncio.run(ti.do_record_interaction(json.dumps({"content": "c", "withIds": ["npc:1", "npc:2"], "pact": {"target": "npc:4"}}), owner="u"))
    assert r["exit_code"] == 0 and seen[0]["pact"] == {"target": "npc:4"}
    r = asyncio.run(ti.do_record_interaction(json.dumps({"content": "c", "withIds": ["npc:1"], "pact": {"target": 7}}), owner="u"))
    assert r["exit_code"] == 0 and "pact" not in seen[1]


def test_tool_schema_advertises_the_pact_with_no_number():
    fn = next(t for t in ts.FUNCTION_TOOL_SCHEMAS if t["function"]["name"] == "recordInteraction")["function"]["parameters"]["properties"]
    assert fn["pact"]["required"] == ["target"]
    assert set(fn["pact"]["properties"]) == {"target", "by"}
