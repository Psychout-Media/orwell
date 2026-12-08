"""ORW-1298 (TC-3.10) acceptance 1 and 2: with the prose-toolless setting on, the narrator's tool set has no state-changing tool the reading decides (ORW-1300) and a state-changing call it returns is ignored and logged. Off by default. Roles only."""
import importlib
import logging

import pytest

at = importlib.import_module("src.agent_tools")
al = importlib.import_module("src.agent_loop")


rt = importlib.import_module("src.reading_turn")


@pytest.fixture(autouse=True)
def _a_fresh_turn():
    rt.clear()
    yield
    rt.clear()


def _on(monkeypatch):
    rt.put(None, "m", {"outcome": "read"})  # this turn's message was read (ORW-1553)
    for k in ("ORWELL_WORLD_FIRST", "ORWELL_READING_CALL", "ORWELL_PROSE_TOOLLESS"):
        monkeypatch.setenv(k, "1")
    monkeypatch.delenv("ORWELL_FLAGS_OFF", raising=False)


def test_the_prose_request_carries_no_state_changing_tool(monkeypatch):
    _on(monkeypatch)
    out = al._narrator_game_allowed(at.GAME_TOOL_KEEP)
    assert not (set(out) & at.NARRATOR_READING_OWNED_TOOLS)
    assert at.NARRATOR_READING_OWNED_TOOLS <= at.NARRATOR_STATE_CHANGING_TOOLS
    assert "getGameState" in out and "whereabouts" in out, "the reads stay"


def test_with_world_first_off_the_set_is_what_it_was(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "0")
    assert al._narrator_game_allowed(at.GAME_TOOL_KEEP) is at.GAME_TOOL_KEEP


def test_on_by_default_once_the_reading_call_is_on(monkeypatch):
    _on(monkeypatch)
    monkeypatch.delenv("ORWELL_PROSE_TOOLLESS", raising=False)
    assert "moveTo" not in al._narrator_game_allowed(at.GAME_TOOL_KEEP)
    monkeypatch.setenv("ORWELL_READING_CALL", "0")
    assert "moveTo" in al._narrator_game_allowed(at.GAME_TOOL_KEEP)


@pytest.mark.parametrize("missing", ["ORWELL_READING_CALL", "ORWELL_WORLD_FIRST", "ORWELL_PROSE_TOOLLESS"])
def test_it_needs_world_first_and_the_reading_call(monkeypatch, missing):
    _on(monkeypatch)
    monkeypatch.setenv(missing, "0")
    assert "moveTo" in al._narrator_game_allowed(at.GAME_TOOL_KEEP)


def test_the_diagnostic_off_profile_wins(monkeypatch):
    _on(monkeypatch)
    monkeypatch.setenv("ORWELL_FLAGS_OFF", "1")
    assert "moveTo" in al._narrator_game_allowed(at.GAME_TOOL_KEEP)


def test_a_state_changing_call_is_ignored_and_logged_by_name_only(monkeypatch, caplog):
    _on(monkeypatch)
    calls = [{"name": "moveTo", "arguments": {"room": "secret words"}}, {"name": "getGameState", "arguments": {}}]
    with caplog.at_level(logging.WARNING):
        kept, _ = al._ignore_state_changing_calls(calls)
    assert [c["name"] for c in kept] == ["getGameState"]
    assert "moveTo" in caplog.text and "secret words" not in caplog.text


def test_a_fenced_block_is_ignored_too_and_off_it_is_untouched(monkeypatch):
    blk = al.ToolBlock("advanceGame", "{}")
    _on(monkeypatch)
    assert al._ignore_state_changing_calls(None, [blk])[1] == []
    monkeypatch.setenv("ORWELL_PROSE_TOOLLESS", "0")
    assert al._ignore_state_changing_calls(None, [blk])[1] == [blk]


def test_the_set_is_inside_the_keep_set_and_leaves_casting_alone():
    assert at.NARRATOR_STATE_CHANGING_TOOLS <= at.GAME_TOOL_KEEP
    assert not ({"createCharacter", "updateCasting"} & at.NARRATOR_STATE_CHANGING_TOOLS)


@pytest.mark.parametrize("outcome", ["fallback:timeout", "fallback:error", "fallback:unsupported", None])
def test_a_turn_that_was_not_read_keeps_the_tools(monkeypatch, outcome):
    """ORW-1553: a fallback, or no reading at all (a card open), leaves the storyteller able to act."""
    _on(monkeypatch)
    rt.start_turn(None)
    if outcome:
        rt.put(None, "m2", {"outcome": outcome})
    assert "moveTo" in al._narrator_game_allowed(at.GAME_TOOL_KEEP)
    calls = [{"name": "confront", "arguments": {}}]
    assert al._ignore_state_changing_calls(calls)[0] == calls


def test_one_owners_reading_never_stands_for_another(monkeypatch):
    _on(monkeypatch)
    rt.put("a", "m", {"outcome": "read"})
    assert "moveTo" not in al._narrator_game_allowed(at.GAME_TOOL_KEEP, "a")
    assert "moveTo" in al._narrator_game_allowed(at.GAME_TOOL_KEEP, "b")
