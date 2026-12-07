"""ORW-1317 (TC-5.8): ONE recorder model call per shown reply writes the open texture (room canon, open ledger, a houseguest's own habits, the scene record).

The three older extractions keep their own prompts, validators and engine writes; only the model call is shared. Driven through the REAL `stream_agent_loop` with a stub model.
Roles only.
"""
import asyncio
import json

import pytest

from tests.test_bank_scene_on_progressed_turn import ROSTER, SCENE, _reset_belt_state  # noqa: F401  (autouse fixture)

WHO = ROSTER[0]["id"]
HERE = [{"id": h["id"], "name": h["name"]} for h in ROSTER]


def _reply(*, scene=True):
    obj = {
        "ledger": {"entries": [{"text": SCENE[:120].split(".")[0], "speaker": WHO, "addressedTo": ["player"], "kind": "plan"}]},
        "room": {"features": ["a chipped mug on the ledge"]},
        "ownLife": {"ownLife": []},
    }
    if scene:
        obj["scene"] = {"withIds": [WHO], "kind": "strategy", "content": "The player and a houseguest talked."}
    return json.dumps(obj)


def _drive(monkeypatch, *, model=None, env=None, narration=SCENE, said=None):
    from src import agent_loop as al
    import src.orwell_engine as oe
    import src.tool_index as ti

    monkeypatch.setenv("ORWELL_GAME_BUILD", "1")
    for k in ("ORWELL_FLAGS_OFF", "ORWELL_POST_TURN_PARALLEL", "ORWELL_RECORD_TEXTURE"):
        monkeypatch.delenv(k, raising=False)
    for k, v in (env or {}).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(al, "get_setting", lambda key, default=None: default)
    monkeypatch.setattr(ti, "get_tool_index", lambda: None)
    monkeypatch.setattr(al, "_loop_break_streak_update", lambda *a, **k: False)
    monkeypatch.setattr("src.orwell_show_brief.show_brief_enabled", lambda: True)

    seen = {"calls": [], "ledger": [], "canon": [], "scene": [], "texture": []}

    async def state(owner=None, **_k):
        return {"phase": "premiere", "moment": "premiere", "week": 1, "beatSeq": 1, "pending": None, "house": ROSTER, "started": True}

    async def advance(*a, **k):
        return {"beatSeq": 2, "phase": "hoh-competition", "pending": None, "event": None}

    async def record(*a, **k):
        seen["scene"].append((a, k))
        return {"eventId": "e1"}

    async def wa(user=None, **k):
        return {"room": "kitchen", "present": HERE, "nearby": []}

    async def here(user=None, **k):
        return []

    async def ledger(payload, user=None, **k):
        seen["ledger"].append(payload)
        return {"accepted": True}

    async def canon(room, feature, user=None, **k):
        seen["canon"].append((room, feature))
        return {"accepted": True}

    async def canon_of(room, user=None, **k):
        return {"entries": [], **({"said": said} if said else {})}

    async def texture(mid, items, user=None, **k):
        seen["texture"].append((mid, items))
        return {"accepted": True, "results": [{"type": "ownLife", "accepted": True}]}

    for n, f in (("get_game_state", state), ("advance_game", advance), ("record_interaction", record), ("whereabouts", wa), ("open_ledger_here", here),
                 ("record_open_ledger", ledger), ("record_room_canon", canon), ("room_canon_of", canon_of), ("record_texture", texture)):
        monkeypatch.setattr(oe, n, f)

    async def llm(**kw):
        system = kw["messages"][0]["content"]
        if not any(m in system for m in ("STANDING physical details", "\"withIds\"", "entries", "ownLife")):
            return "{}"
        seen["calls"].append(kw)
        return await model(kw) if model else _reply()

    monkeypatch.setattr("src.llm_core.llm_call_async", llm)

    async def _noop(*a, **k):
        return False

    for n in ("_auto_record_deal", "_auto_confide", "_auto_expose_secret", "_auto_trade_secret", "_auto_move_player", "_auto_move_npc", "_auto_alliance", "_auto_promise",
              "_auto_talk_alone", "_auto_record_promise", "_auto_answer_deal_offer"):
        monkeypatch.setattr(al, n, _noop)

    async def _none_moves(*a, **k):
        return None, None

    async def _no_merged(*a, **k):
        return {"scene": None, "npcMoves": None, "playerRoom": None}

    monkeypatch.setattr(al, "_gather_move_extractions", _none_moves)
    monkeypatch.setattr(al, "_merged_turn_extract", _no_merged)
    monkeypatch.setattr(al, "_note_belt", lambda *a, **k: None)

    async def stream(candidates, messages, **kwargs):
        yield 'data: ' + json.dumps({"delta": narration}) + '\n\n'
        yield 'data: ' + json.dumps({"type": "finish", "reason": "stop"}) + '\n\n'
        yield "data: [DONE]\n\n"

    monkeypatch.setattr(al, "stream_llm_with_fallback", stream)

    oe.stash_noted_message_id("u", "m1")

    async def run():
        msgs = [{"role": "user", "content": f"I pull {ROSTER[0]['name']} aside and ask where their head is at."}]
        async for _ in al.stream_agent_loop("https://api.deepseek.com/chat/completions", "deepseek-flash", msgs, max_rounds=3, game_mode="game", owner="u", session_id="s1"):
            pass

    asyncio.run(run())
    return seen


def test_one_recorder_call_per_shown_reply_at_temperature_zero(monkeypatch):
    seen = _drive(monkeypatch)
    assert len(seen["calls"]) == 1, [c["messages"][0]["content"][:80] for c in seen["calls"]]
    kw = seen["calls"][0]
    assert kw["temperature"] == 0 and kw["call_class"] == "utility-extraction"
    system = kw["messages"][0]["content"]
    for key in ('"ledger"', '"room"', '"scene"', '"ownLife"'):
        assert key in system
    assert seen["canon"] == [("kitchen", "a chipped mug on the ledge")]
    assert len(seen["ledger"]) == 1


def test_a_reply_without_the_scene_section_falls_back_to_the_scene_call(monkeypatch):
    """The consequence guarantee (0055) survives a model that drops a section."""
    async def model(kw):
        if '"ledger"' in kw["messages"][0]["content"]:
            return _reply(scene=False)
        return json.dumps({"withIds": [WHO], "kind": "strategy", "content": "They talked."})

    seen = _drive(monkeypatch, model=model)
    assert len(seen["calls"]) == 2


def test_a_failed_recorder_call_still_leaves_the_scene_its_own_call(monkeypatch):
    async def model(kw):
        if '"ledger"' in kw["messages"][0]["content"]:
            raise RuntimeError("model down")
        return json.dumps({"withIds": [WHO], "kind": "strategy", "content": "They talked."})

    seen = _drive(monkeypatch, model=model)
    assert len(seen["calls"]) == 2 and seen["ledger"] == [] and seen["canon"] == []


def test_the_off_switch_restores_the_three_separate_calls(monkeypatch):
    seen = _drive(monkeypatch, env={"ORWELL_RECORD_TEXTURE": "0"})
    assert len(seen["calls"]) == 3


def test_what_a_houseguest_says_about_their_life_reaches_the_engine(monkeypatch):
    """ORW-1312 (TC-5.2), criterion 1 through the real loop with a stub narrator: the statement is handed over as biography, and the recorder was shown what they already said."""
    line = "I grew up over a bakery in Duluth"
    narration = f'{SCENE} "{line}," {ROSTER[0]["name"]} says, leaning on the counter.'

    async def model(kw):
        obj = json.loads(_reply())
        obj["ownLife"] = {"ownLife": [{"npcId": WHO, "category": "biography", "text": line, "contradicts": "canon:3"}]}
        return json.dumps(obj)

    seen = _drive(monkeypatch, model=model, narration=narration, said=[{"id": "canon:3", "npcId": WHO, "text": "I never left the coast"}])
    assert len(seen["calls"]) == 1
    assert "canon:3" in seen["calls"][0]["messages"][-1]["content"]
    assert seen["texture"] == [("m1", [{"type": "ownLife", "entry": {"npcId": WHO, "category": "biography", "text": line, "contradicts": "canon:3"}}])]
