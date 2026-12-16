"""ORW-1678 (0151 follow-up): the turn's reading says what the player did about a source (a "who told you that?" ask, or an answer to a houseguest's), and the engine's text resolver for that message is handed it.
No word is read here. Roles only."""
import asyncio
import importlib

import pytest

importlib.import_module("src.agent_tools")
rc = importlib.import_module("src.reading_call")
rd = importlib.import_module("src.reading_dispose")
oe = importlib.import_module("src.orwell_engine")

ROSTER = {"hg1": "Alpha Stone", "hg2": "Bravo Reed"}


def _call(kind, ids=(), declined=None, sure=True):
    p = {"kind": kind, "targets": {"ids": list(ids)}, "words": "x", "pressed": [], "sure": sure}
    if declined is not None:
        p["declined"] = declined
    return [{"name": rc.TOOL_NAME, "arguments": {"proposals": [p]}}]


def test_the_two_kinds_are_known_and_game_changing():
    assert "source-ask" in rc.KINDS and "source-answer" in rc.KINDS
    assert "source-ask" in rc.GAME_CHANGING and "source-answer" in rc.GAME_CHANGING
    assert "declined" in rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]


def test_validate_keeps_roster_ids_and_a_sure_decline_only():
    ans = rc.validate(_call("source-answer", ["hg1", "ghost"], declined=True), roster=ROSTER, rooms=[])
    assert ans[0]["targets"]["ids"] == ["hg1"] and ans[0]["declined"] is True
    guess = rc.validate(_call("source-answer", [], declined=True, sure=False), roster=ROSTER, rooms=[])
    assert guess[0]["kind"] == "talk" and "declined" not in guess[0]  # a guess is no answer


def test_source_from_reads_the_typed_ask_the_typed_answer_and_none():
    f = lambda calls: rd.source_from(rc.validate(calls, roster=ROSTER, rooms=[]), roster=ROSTER)
    assert f(_call("source-ask", ["hg2"])) == {"kind": "ask", "who": ["hg2"]}
    assert f(_call("source-ask")) == {"kind": "ask", "who": []}
    assert f(_call("source-answer", ["hg1"])) == {"kind": "answer", "named": ["hg1"]}
    assert f(_call("source-answer", [], declined=True)) == {"kind": "answer", "named": [], "declined": True}
    assert f(_call("talk", ["hg1"])) == {"kind": "none"}
    assert rd.source_from([], roster=ROSTER) == {"kind": "none"}


def test_the_engine_call_for_that_message_carries_the_reading_and_no_other_does(monkeypatch):
    sent = []

    async def fake_call(tool, args, user=None):
        sent.append((tool, args))
        return {}

    monkeypatch.setattr(oe, "_call", fake_call)
    oe.note_source_read("u", "m7", {"kind": "answer", "named": ["hg1"], "declined": True})
    asyncio.new_event_loop().run_until_complete(oe.resolve_player_move("words", "move:m7", user="u", skip=["move", "bed"]))
    assert sent[-1][1]["source"] == {"kind": "answer", "named": ["hg1"], "declined": True}
    asyncio.new_event_loop().run_until_complete(oe.resolve_player_move("words", "move:m8", user="u"))  # another message: nothing stale rides along
    assert "source" not in sent[-1][1]
    asyncio.new_event_loop().run_until_complete(oe.resolve_player_move("I take a bed.", "actfirst-bed:m7:0", user="u"))
    assert "source" not in sent[-1][1]
    oe.note_source_read("u", "m9", {"kind": "none"})
    asyncio.new_event_loop().run_until_complete(oe.resolve_player_move("words", "move:m9", user="u"))
    assert sent[-1][1]["source"] == {"kind": "none"}
    oe.note_source_read("u", None, None)
