"""ORW-1248 (R2-5): a pitch made over several messages is read with the player's earlier messages, not only the last reply. Roles only; the model and the engine are stubs."""
import asyncio
import importlib
from types import SimpleNamespace

import pytest

importlib.import_module("src.agent_tools")
rt = importlib.import_module("src.reading_turn")
base = importlib.import_module("test_orw1289_reading_turn")


def _msg(role, content):
    return SimpleNamespace(role=role, content=content, metadata={})


def _sess(*rows):
    return SimpleNamespace(history=[_msg(r, c) for r, c in rows])


def test_the_earlier_player_messages_come_oldest_first_and_the_current_one_is_left_out():
    s = _sess(("user", "one"), ("assistant", "a"), ("user", "two"), ("assistant", "b"), ("user", "three"), ("user", "four"), ("user", "now"))
    got = rt.recent_player_lines(s, "now")
    assert [h["content"] for h in got] == ["two", "three", "four"]
    assert all(h["role"] == "user" for h in got)


def test_a_history_without_the_current_message_keeps_every_recent_one():
    s = _sess(("user", "one"), ("user", "two"))
    assert [h["content"] for h in rt.recent_player_lines(s, "now")] == ["one", "two"]


def test_no_session_or_a_broken_one_gives_nothing():
    assert rt.recent_player_lines(None, "now") == []
    assert rt.recent_player_lines(SimpleNamespace(history=7), "now") == []


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    rt.clear()
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.setenv("ORWELL_READING_CALL", "1")
    yield
    rt.clear()


def test_the_reading_call_sees_the_earlier_messages_then_the_last_reply():
    call = base.Call()
    s = _sess(("user", "I want the four of us to stick together."), ("assistant", "They agree firmly."), ("user", "So, agreed?"))
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(rt.read_before_narrator("So, agreed?", "u1248", "m1", sess=s, previous_reply="They agree firmly.", call=call, engine=base.Engine()))
    finally:
        loop.close(); asyncio.set_event_loop(asyncio.new_event_loop())
    msgs = call.kw[0]["messages"]
    body = [m["content"] for m in msgs[1:-1]]
    assert body == ["I want the four of us to stick together.", "They agree firmly."]
    assert "So, agreed?" in msgs[-1]["content"]
