"""ORW-1523: asking whoever walked in for privacy, on both paths: the reading call's `ask-privacy` (disposed before the narrator) and the narrator's own lever `askForPrivacy`. Roles only; no network."""
import asyncio
import json

from src import act_first as af
from src import agent_tools, reading_call as rc, reading_dispose as rd, tool_implementations, tool_schemas

ROSTER = {"npc:1": "Houseguest One", "npc:2": "Houseguest Two"}


def _run(c):
    return asyncio.run(c)


class _Engine:
    def __init__(self, left=True, outcome="asked"):
        self.calls, self.left, self.outcome = [], left, outcome

    async def get_game_state(self, user=None):
        return {"started": True, "house": [{"id": i, "name": n} for i, n in ROSTER.items()]}

    async def whereabouts(self, user=None):
        return {"room": "kitchen"}

    async def game_status(self, user=None):
        return {}

    async def ask_for_privacy(self, npc_ids=None, idempotency_key=None, user=None):
        self.calls.append((npc_ids, idempotency_key))
        return {"outcome": self.outcome, "answers": [{"id": "npc:2", "name": "Houseguest Two", "left": self.left}] if self.outcome == "asked" else []}


def _reading(**p):
    raw = [{"name": rc.TOOL_NAME, "arguments": {"proposals": [{"kind": "ask-privacy", "words": "can you give us a few minutes", "sure": True, "targets": {"ids": ["npc:2"]}, **p}]}}]
    return {"outcome": "read", "proposals": rc.validate(raw, roster=ROSTER, rooms=["kitchen"])}


def _dispose(engine, reading, monkeypatch):
    monkeypatch.setattr(rc, "enabled", lambda: True)
    return _run(rd.dispose_before_narrator("can you give us a few minutes?", "u1523", "c1", engine=engine, reading=reading))


def test_a_polite_request_is_asked_of_the_engine_and_the_narrator_is_told_they_left(monkeypatch):
    e = _Engine(left=True)
    assert _dispose(e, _reading(), monkeypatch) is True
    assert e.calls == [(["npc:2"], "privacy:c1")]
    assert "STEPPED OUT" in af._STASH["u1523"]["notes"][0]


def test_a_refusal_is_told_as_staying(monkeypatch):
    seen = {}
    monkeypatch.setattr(af, "put_stash", lambda key, payload: seen.update(payload))
    assert _dispose(_Engine(left=False), _reading(), monkeypatch) is True
    assert "STAYED" in seen["notes"][0]


def test_nobody_to_ask_leaves_the_turn_to_the_ordinary_paths(monkeypatch):
    assert _dispose(_Engine(outcome="nobody"), _reading(), monkeypatch) is False


def test_an_unsure_reading_asks_nobody(monkeypatch):
    e = _Engine()
    _dispose(e, _reading(sure=False), monkeypatch)
    assert e.calls == []


def test_the_lever_is_wired_for_the_narrator(monkeypatch):
    assert "askForPrivacy" in [t["function"]["name"] for t in tool_schemas.FUNCTION_TOOL_SCHEMAS]
    assert "askForPrivacy" in tool_schemas.ORWELL_GAME_TOOLS
    assert "askForPrivacy" in agent_tools.TOOL_TAGS and "askForPrivacy" in agent_tools.GAME_TOOL_KEEP
    from src import orwell_engine
    seen = {}

    async def _call(tool, args, user=None):
        seen.update(tool=tool, args=args)
        return {"outcome": "nobody", "answers": []}

    async def _noop(owner, res):
        return None

    monkeypatch.setattr(orwell_engine, "_call", _call)
    monkeypatch.setattr(tool_implementations, "_refresh_after_model_progression", _noop)
    out = _run(tool_implementations.do_ask_for_privacy(json.dumps({"npcIds": ["npc:2"]}), owner="u1523"))
    assert out["exit_code"] == 0 and seen == {"tool": "askForPrivacy", "args": {"npcIds": ["npc:2"]}}
