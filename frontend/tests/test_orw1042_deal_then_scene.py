"""ORW-1042 point 4(b): an applied deal back-fill folds its own partners, and the scene belt still folds everyone else in the scene.

Before: a deal back-fill that applied set the turn's record counter to 1, which switched the scene-record belt off for the whole turn. A deal struck with
one houseguest in a scene that also engaged another left the other with no fold. Now the scene belt runs, skipping only the houseguests the deal folded.
Roles only; no names."""
import asyncio
import os

from src import agent_loop as al

_HOUSE = [{"id": "npc:3", "name": "A Houseguest"}, {"id": "npc:5", "name": "Another Houseguest"}]
_BOTH_PRESENT = {"room": "kitchen", "present": [{"id": "npc:3", "name": "A Houseguest"}, {"id": "npc:5", "name": "Another Houseguest"}]}


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


def _drive(monkeypatch, skip_ids):
    cap = {"record_called": False}

    async def fake_llm(*a, **k):
        return '{"withIds":["npc:3","npc:5"],"kind":"bonding","content":"x"}'

    async def fake_record(content, with_ids=None, kind=None, consequence=None, expected_beat_seq=None, idempotency_key=None, felt_minutes=None, user=None):
        cap["record_called"] = True
        cap["with_ids"] = with_ids
        return {"recorded": True, "beatSeq": 1}

    async def fake_whereabouts(user=None):
        return _BOTH_PRESENT

    from src import llm_core, orwell_engine as oe
    from routes import chat_helpers
    chat_helpers._LAST_BEAT_SEQ["owner"] = 1
    monkeypatch.setattr(llm_core, "llm_call_async", fake_llm)
    monkeypatch.setattr(oe, "record_interaction", fake_record)
    monkeypatch.setattr(oe, "whereabouts", fake_whereabouts)
    ok = _run(al._auto_record_scene(narration="They talked by the counter for a while.", last_user="Let's talk strategy",
                                    house=_HOUSE, endpoint_url="http://x", model="m", headers={}, owner="owner", skip_ids=skip_ids))
    return ok, cap


def test_the_scene_folds_the_houseguest_the_deal_did_not(monkeypatch):
    ok, cap = _drive(monkeypatch, {"npc:3"})
    assert ok is True and cap["with_ids"] == ["npc:5"]


def test_a_scene_only_with_the_deal_partner_folds_nothing_more(monkeypatch):
    ok, cap = _drive(monkeypatch, {"npc:3", "npc:5"})
    assert ok is False and cap["record_called"] is False


def test_no_skip_folds_everyone(monkeypatch):
    ok, cap = _drive(monkeypatch, None)
    assert ok is True and cap["with_ids"] == ["npc:3", "npc:5"]


def test_the_chain_hands_the_deal_partners_to_the_scene_belt():
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "agent_loop.py"), encoding="utf-8").read()
    # only a deal that alone closed the record counter hands over its partners (a model-recorded turn keeps the scene belt off)
    assert "if _turn_record_nudges == 0:\n                                    _deal_folded_ids = {d for d in _applied_deals if d}" in src
    assert "(_turn_record_nudges < _MAX_RECORD_NUDGES_PER_TURN or _deal_folded_ids)" in src
    assert "skip_ids=_deal_folded_ids or None" in src
