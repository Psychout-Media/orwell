"""ORW-863 part 1: a touch had warm words but no effect because the scene record did not know a physical-affection gesture is a romance beat.

The engine has no touch-specific rule and gets none (the Coordinator's call, 12-05): a touch moves the hidden attraction/bond only through the scene fold, and the closed kind that carries a flirt is
`showmance`. So the extraction instruction tells the model to pick `showmance` (not `bonding`) for a flirt or a romantic/physical-affection gesture toward a houseguest as more than a friend, and the
belt passes the model's `showmance` through to `recordInteraction` unchanged. The extraction model is faked; nothing is spent. Roles only."""
import asyncio
import importlib

from src import agent_loop as al

chat_helpers = importlib.import_module("routes.chat_helpers")
orwell_engine = importlib.import_module("src.orwell_engine")
llm_core = importlib.import_module("src.llm_core")

HOUSE = [{"id": "npc:10", "name": "Role One"}, {"id": "npc:12", "name": "Role Two"}]
PRESENT = [{"id": "npc:10", "name": "Role One"}]


def test_the_instruction_sends_a_touch_toward_someone_the_player_is_drawn_to_to_showmance():
    ins = al._SCENE_EXTRACT_INSTRUCTIONS
    assert "ORW-863" in ins and "showmance, not bonding" in ins
    assert "touch" in ins and "kiss" in ins and "cuddle" in ins and "held hand" in ins


def test_a_scene_the_model_classes_as_showmance_is_recorded_as_showmance(monkeypatch):
    cap = {}

    async def fake_llm(*a, **k):
        return '{"withIds":["npc:10"],"kind":"showmance","content":"the player reached for a hand and held it"}'

    async def fake_record(content, with_ids=None, kind=None, consequence=None, expected_beat_seq=None, idempotency_key=None, felt_minutes=None, user=None):
        cap["kind"], cap["with_ids"] = kind, with_ids
        return {"recorded": True, "beatSeq": 2}

    async def fake_wb(user=None):
        return {"room": "backyard", "present": PRESENT, "nearby": []}

    chat_helpers._LAST_BEAT_SEQ["owner"] = 1
    monkeypatch.setattr(llm_core, "llm_call_async", fake_llm)
    monkeypatch.setattr(orwell_engine, "record_interaction", fake_record)
    monkeypatch.setattr(orwell_engine, "whereabouts", fake_wb)
    ok = asyncio.get_event_loop().run_until_complete(
        al._auto_record_scene("A quiet moment by the pool.", "I reach over and take your hand, holding it a little longer than a friend would.", HOUSE, "http://x", "m", {}, "owner"))
    assert ok is True and cap == {"kind": "showmance", "with_ids": ["npc:10"]}, cap
