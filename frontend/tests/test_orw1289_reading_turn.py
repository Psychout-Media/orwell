"""ORW-1289 (TC-3.1 slice 2): the reading call runs once per player message, only under world first, before the narrator, and never changes the turn. Roles only; the model and the engine are stubs."""
import asyncio
import importlib
import pathlib

import pytest

importlib.import_module("src.agent_tools")
rc = importlib.import_module("src.reading_call")
rt = importlib.import_module("src.reading_turn")


def _run(c):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(c)
    finally:
        loop.close(); asyncio.set_event_loop(asyncio.new_event_loop())


class Engine:
    def __init__(self, pending=None, started=True):
        self.pending, self.started = pending, started

    async def get_game_state(self, user=None):
        return {"started": self.started, "house": [{"id": "npc:1", "name": "Role Alpha", "status": "active"}]}

    async def game_status(self, user=None):
        return {"pending": self.pending}

    async def whereabouts(self, user=None):
        return {"room": "kitchen", "present": []}


class Call:
    def __init__(self, exc=None):
        self.n, self.kw, self.exc = 0, [], exc

    async def __call__(self, **kw):
        self.n += 1; self.kw.append(kw)
        if self.exc:
            raise self.exc
        return [{"name": rc.TOOL_NAME, "arguments": {"proposals": [{"kind": "move", "words": "go", "targets": {"room": "kitchen"}}]}}]


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    rt.clear()
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.setenv("ORWELL_READING_CALL", "1")
    yield
    rt.clear()


def _go(call, msg="m1", eng=None, text="I go to the kitchen."):
    return _run(rt.read_before_narrator(text, "u1289", msg, call=call, engine=eng or Engine()))


def test_one_reading_per_message_and_a_retry_reuses_it():
    c = Call()
    a = _go(c)
    b = _go(c)  # the same client message id again: a retry or a second window
    assert c.n == 1 and a is b and a["outcome"] == "read"
    assert rt.take("u1289", "m1")["proposals"][0]["kind"] == "move"
    _go(c, msg="m2")
    assert c.n == 2


def test_the_request_is_the_forced_tool_at_temperature_zero():
    c = Call(); _go(c)
    assert c.kw[0]["tool_choice"] == rc.TOOL_CHOICE and c.kw[0]["temperature"] == 0.0


def test_off_without_world_first_and_off_with_world_first_alone(monkeypatch):
    for gone in ("ORWELL_WORLD_FIRST", "ORWELL_READING_CALL"):
        monkeypatch.setenv("ORWELL_WORLD_FIRST", "1"); monkeypatch.setenv("ORWELL_READING_CALL", "1")
        monkeypatch.setenv(gone, "0")  # ORW-1247: world first is on by default, so "off" is an explicit 0
        c = Call()
        assert _go(c) is None and c.n == 0 and rt.take("u1289") is None, gone


def test_a_card_decision_open_or_no_game_reads_nothing():
    c = Call()
    assert _go(c, eng=Engine(pending={"kind": "nominations"})) is None
    assert _go(c, eng=Engine(started=False)) is None
    assert c.n == 0


def test_a_failed_call_leaves_a_talk_fallback_and_nothing_raised():
    c = Call(exc=RuntimeError("boom"))
    r = _go(c)
    assert r["outcome"] == "fallback:error" and r["proposals"][0]["kind"] == "talk"


def test_a_blank_message_reads_nothing():
    assert _go(Call(), text="  ") is None


def test_wired_after_the_move_slots_and_the_summon_and_before_the_framing():
    src = pathlib.Path(__file__).resolve().parents[1].joinpath("routes", "chat_helpers.py").read_text(encoding="utf-8")
    i_summon = src.index("await summon_before_narrator(message, user, client_msg_id)")
    i_read = src.index("await read_before_narrator(message, user, client_msg_id")
    i_frame = src.index("_fe_src = front_end_context_sources(incognito=incognito)")
    assert i_summon < i_read < i_frame
    assert src.count("read_before_narrator(") == 1
