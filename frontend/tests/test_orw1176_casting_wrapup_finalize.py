"""ORW-1176 (prod 2026-11-28): the casting interviewer closed a turn with "One last thing... Give me a second." and made no createCharacter
call; the finalize only ran 8 minutes later, from the forced fallback, after the player nudged. These drive the REAL stream_agent_loop in casting
mode with a stubbed model:

  - a reply that announces the wrap-up finalizes in the SAME turn, with no player readiness message and no lull;
  - the finalize is HELD while the engine reports the player's age or look not on file (no age 0 / blank look reaches the game);
  - an ordinary reply that ends on a question never finalizes.
"""
import asyncio
import json

from src import agent_loop as al


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


_VIEW = {"ready": True, "finalizable": True, "identityOnFile": True,
         "known": {"playerName": "P", "backstory": "x", "motivation": "y", "personaArchetype": "z"},
         "missing": [], "next": None}


def _drive(monkeypatch, *, reply, casting_view, last_user="Honestly I just like to win, and I talk a lot."):
    monkeypatch.delenv("ORWELL_GAME_BUILD", raising=False)
    monkeypatch.setattr(al, "get_setting", lambda key, default=None: default)
    import src.tool_index as ti
    monkeypatch.setattr(ti, "get_tool_index", lambda: None)
    import src.orwell_engine as oe

    async def fake_state(user=None):
        return {"started": False, "moment": "character-creation", "casting": casting_view}
    monkeypatch.setattr(oe, "get_game_state", fake_state)

    async def _empty_extract(*a, **k):
        return ""
    monkeypatch.setattr("src.llm_core.llm_call_async", _empty_extract)

    async def _noop_update(fields, user=None):
        return {}
    monkeypatch.setattr(oe, "update_casting", _noop_update)

    force_calls = []
    import src.tool_implementations as timpl

    async def force_spy(content, owner=None):
        force_calls.append(owner)
        return {"output": json.dumps({"started": True}), "exit_code": 0}
    monkeypatch.setattr(timpl, "do_create_character", force_spy)

    rounds = {"n": 0}

    async def fake_stream(candidates, messages, **kwargs):
        rounds["n"] += 1
        if rounds["n"] == 1:
            yield "data: " + json.dumps({"delta": reply}) + "\n\n"
        else:
            yield "data: " + json.dumps({"delta": "Welcome to the house."}) + "\n\n"
        yield "data: [DONE]\n\n"
    monkeypatch.setattr(al, "stream_llm_with_fallback", fake_stream)

    async def drive():
        gen = al.stream_agent_loop(
            "https://openrouter.ai/api/v1/chat/completions", "deepseek/deepseek-v4-pro",
            [{"role": "system", "content": "You are the casting producer."},
             {"role": "user", "content": last_user}],
            owner="P", game_mode="casting", max_rounds=3)
        async for _ in gen:
            pass

    al._CASTING_STALL_LEVEL.pop("P", None)
    al._CASTING_SUBSTANCE_LEVEL.pop("P", None)
    _run(drive())
    return force_calls


def test_wrapup_announcement_finalizes_in_the_same_turn(monkeypatch):
    calls = _drive(monkeypatch, reply="Good. One last thing... Give me a second.", casting_view=_VIEW)
    assert calls == ["P"], "the interviewer announced the wrap-up; createCharacter must run in that reply"


def test_wrapup_with_age_or_look_missing_is_held(monkeypatch):
    view = dict(_VIEW, identityOnFile=False)
    calls = _drive(monkeypatch, reply="That's everything I need. Give me a second.", casting_view=view)
    assert calls == [], "a finalize must wait until the player's age and look are on file"


def test_a_reply_that_ends_on_a_question_never_finalizes(monkeypatch):
    calls = _drive(monkeypatch, reply="Give me a second... what do you do when the house turns on you?", casting_view=_VIEW)
    assert calls == []


def test_an_ordinary_reply_does_not_finalize(monkeypatch):
    calls = _drive(monkeypatch, reply="Got it. Tell me about the last time you lied to win.", casting_view=_VIEW)
    assert calls == []


def test_wrapup_detector_shapes():
    f = al._reply_announces_casting_wrapup
    assert f("One last thing... Give me a second.")
    assert f("That's everything I need from you.")
    assert f("Let me get your card put together.")
    assert not f("")
    assert not f("Give me a second, is that really your answer?")
    assert not f("Tell me about your family.")


def test_identity_gate_treats_a_view_without_the_key_as_on_file():
    assert al._casting_identity_on_file({"ready": True}) is True
    assert al._casting_identity_on_file({"identityOnFile": False}) is False
    assert al._casting_identity_on_file({"identityOnFile": True}) is True
