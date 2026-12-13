"""ORW-854 (2): the player is INVITED to the Diary Room, never sent. The model's own moveTo into the Diary Room reached the engine with no
guard (only the auto-move belt had one, ORW-734b). Through the REAL `execute_tool_block` dispatcher, the way the model's call arrives:
a Diary Room move the player's words did not ask for never reaches the engine; one they asked for does; other rooms are untouched. Roles only."""
import asyncio
import importlib
import json

import pytest

importlib.import_module("src.agent_tools")  # prime the agent_tools <-> tool_schemas cycle
import src.orwell_engine as oe  # noqa: E402
import src.tool_implementations as ti  # noqa: E402
import src.tool_execution as te  # noqa: E402


def _run(c):
    return asyncio.new_event_loop().run_until_complete(c)


class _Block:
    def __init__(self, tool_type, content):
        self.tool_type = tool_type
        self.content = content


@pytest.fixture
def engine(monkeypatch):
    calls = []

    async def _move(room, user=None, **_k):
        calls.append(room)
        return {"room": "diary-room" if "diary" in str(room).lower() or str(room).lower() == "dr" else str(room), "present": [], "nearby": []}

    monkeypatch.setattr(oe, "move_to", _move)
    monkeypatch.setattr(ti, "_note_narrator_view", lambda *a, **k: None)
    return calls


def _model_moves(room, player_words):
    tok = ti.PLAYER_TURN_TEXT.set(player_words)
    try:
        return _run(te.execute_tool_block(_Block("moveTo", json.dumps({"room": room})), owner="u854"))
    finally:
        ti.PLAYER_TURN_TEXT.reset(tok)


@pytest.mark.parametrize("room", ["diary-room", "Diary Room", "the diary room", "diary", "DR", "dia"])
def test_a_diary_room_move_the_player_did_not_ask_for_never_reaches_the_engine(engine, room):
    desc, res = _model_moves(room, "what did everyone vote last night?")
    assert desc == "moveTo" and res["exit_code"] == 0
    assert engine == [], f"the model walked the player into the Diary Room on {room!r}"
    out = json.loads(res["output"])
    assert out["moved"] is False and out["moveRefused"]["reason"] == "diary-room-not-asked"


def test_the_players_own_words_take_them_in(engine):
    _, res = _model_moves("diary-room", "I'm heading to the diary room to vent")
    assert engine == ["diary-room"] and res["exit_code"] == 0


def test_another_room_is_untouched(engine):
    _model_moves("kitchen", "grab a snack")
    _model_moves("dining-room", "sit down")
    assert engine == ["kitchen", "dining-room"]


def test_the_players_own_move_path_is_not_the_models(engine):
    """do_move_to without model_driven (the player's own move, act-first / follow paths) is unchanged."""
    tok = ti.PLAYER_TURN_TEXT.set("")
    try:
        _run(ti.do_move_to(json.dumps({"room": "diary-room"}), owner="u854"))
    finally:
        ti.PLAYER_TURN_TEXT.reset(tok)
    assert engine == ["diary-room"]
