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


# ── review of #4336 ──

@pytest.mark.parametrize("room", ["dia room", "aryroom", "diar"])
def test_every_spelling_the_engine_resolves_to_the_diary_room_is_guarded(engine, room):
    """The guard reads the argument the way the engine's resolver does (src/domain/house.ts resolveRoom: per-word prefixes, the flat-form prefix and substring), so a
    short or partial spelling the engine would walk into the Diary Room is refused too."""
    desc, res = _model_moves(room, "what did everyone vote last night?")
    assert engine == [], f"the model walked the player into the Diary Room on {room!r}"
    assert json.loads(res["output"])["moveRefused"]["reason"] == "diary-room-not-asked"


def _themed(monkeypatch, names):
    import src.agent_loop as al
    monkeypatch.setattr(al, "_season_room_names", lambda owner: names)


def test_the_seasons_themed_diary_room_name_is_guarded(engine, monkeypatch):
    _themed(monkeypatch, {"diary-room": "The Confessional Pod"})
    _, res = _model_moves("The Confessional Pod", "what did everyone vote last night?")
    assert engine == [] and json.loads(res["output"])["moveRefused"]["reason"] == "diary-room-not-asked"


def test_another_rooms_themed_name_is_never_read_as_the_diary_room(engine, monkeypatch):
    """'Booth' is one of the Diary Room's plain words, but a value that names another room (the Landing as 'the Ticket Booth') is that room."""
    _themed(monkeypatch, {"landing": "the Ticket Booth", "diary-room": "The Confessional Pod"})
    _model_moves("the Ticket Booth", "let's go up")
    assert engine == ["the Ticket Booth"]


def test_a_refused_move_is_not_an_applied_move_downstream():
    """The refusal comes back with exit code 0; the agent loop must not count it as the model's move (`_moved`) or as a committed change."""
    import src.agent_loop as al
    refused = {"tool": "moveTo", "exit_code": 0, "output": json.dumps({"moved": False, "moveRefused": {"reason": "diary-room-not-asked", "detail": "x"}})}
    moved = {"tool": "moveTo", "exit_code": 0, "output": json.dumps({"room": "kitchen", "present": []})}
    assert [e["tool"] for e in al._landed_tool_events([refused])] == []
    assert [e["tool"] for e in al._landed_tool_events([moved])] == ["moveTo"]
    assert al._faith_event_applied(refused) is False
    assert al._faith_event_applied(moved) is True
