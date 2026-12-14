"""ORW-1072: extraction validators never invent silently.

- A houseguest's move whose destination the narration never names ("she storms off") is refused and counted, never sent to a room the
  extraction guessed; a named destination (in narration or in a spoken line) still moves them.
- A scene whose extraction gave no kind or no content still records with the floor kind / generic line, but the stand-in is counted.

SYNC tests only (pytest-asyncio AUTO mode) - drive coroutines via run_until_complete, never asyncio.run().
"""

import asyncio
import importlib

al = importlib.import_module("src.agent_loop")
orwell_engine = importlib.import_module("src.orwell_engine")
llm_core = importlib.import_module("src.llm_core")

_HOUSE = [{"id": "npc:1", "name": "Houseguest One"}, {"id": "npc:2", "name": "Houseguest Two"}]


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


def _wire_moves(monkeypatch, extraction_json, calls):
    async def fake_llm(*a, **k):
        return extraction_json

    async def fake_move_houseguest(houseguest_id, room, user=None):
        calls.append((houseguest_id, room))
        return {"status": "moved", "whereabouts": {"room": room, "present": [], "nearby": []}}

    monkeypatch.setattr(llm_core, "llm_call_async", fake_llm)
    monkeypatch.setattr(orwell_engine, "move_houseguest", fake_move_houseguest)


def _drops(key):
    return al._VALIDATOR_DROPS.get(key, 0)


def _wire_scene(monkeypatch, extraction_json, recorded):
    async def fake_llm(*a, **k):
        return extraction_json

    async def fake_record(content, with_ids=None, kind=None, consequence=None, expected_beat_seq=None, idempotency_key=None, felt_minutes=None, user=None, **kw):
        recorded.append({"content": content, "kind": kind})
        return {"ok": True}

    monkeypatch.setattr(llm_core, "llm_call_async", fake_llm)
    monkeypatch.setattr(orwell_engine, "record_interaction", fake_record)


def test_scene_stand_ins_are_counted(monkeypatch):
    recorded = []
    _wire_scene(monkeypatch, '{"withIds":["npc:1"]}', recorded)
    k0, c0 = _drops("scene:kind-defaulted"), _drops("scene:content-defaulted")
    _run(al._auto_record_scene("we talked by the pool", "talk", [{"id": "npc:1", "name": "Houseguest One"}], "url", "m", {}, "owner"))
    assert _drops("scene:kind-defaulted") == k0 + 1
    assert _drops("scene:content-defaulted") == c0 + 1
