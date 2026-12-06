"""ORW-1188: the narrator's own joinAlliance tool offers `inviter`, and the FE tool forwards it (the belt of ORW-1178 was the only path before)."""
import asyncio
import json

import src.agent_tools  # noqa: F401  (import order: agent_tools first, as the sibling tests do)
from src import orwell_engine, tool_implementations
from src import tool_schemas


def _schema():
    return next(t["function"] for t in tool_schemas.FUNCTION_TOOL_SCHEMAS if t.get("function", {}).get("name") == "joinAlliance")


def test_schema_offers_inviter_and_no_longer_requires_alliance_id():
    params = _schema()["parameters"]
    assert "inviter" in params["properties"]
    assert "allianceId" not in params.get("required", [])


def test_inviter_alone_is_forwarded_to_the_engine(monkeypatch):
    seen = {}

    async def fake(alliance_id, **kw):
        seen.update(alliance_id=alliance_id, **kw)
        return {"ok": True}

    monkeypatch.setattr(orwell_engine, "join_alliance", fake)
    out = asyncio.run(tool_implementations.do_join_alliance(json.dumps({"inviter": "npc:1"}), owner="u"))
    assert out["exit_code"] == 0
    assert seen == {"alliance_id": "", "user": "u", "inviter": "npc:1"}


def test_neither_id_is_refused_before_the_engine(monkeypatch):
    async def boom(*a, **k):
        raise AssertionError("must not reach the engine")

    monkeypatch.setattr(orwell_engine, "join_alliance", boom)
    out = asyncio.run(tool_implementations.do_join_alliance("{}", owner="u"))
    assert out["exit_code"] == 1
