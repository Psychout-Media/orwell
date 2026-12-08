"""ORW-1297 (TC-3.9) slice 3, acceptance 1: under world first the narrator's tool set has no advanceGame. Red on main. Roles only."""
import importlib

import pytest

importlib.import_module("src.agent_tools")
al = importlib.import_module("src.agent_loop")
at = importlib.import_module("src.agent_tools")


def test_world_first_takes_advancegame_out_of_the_narrators_set(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    out = al._narrator_game_allowed(at.GAME_TOOL_KEEP)
    assert "advanceGame" not in out and "submitDecision" in out and "runCompetition" in out


def test_off_the_set_is_unchanged(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "0")
    assert al._narrator_game_allowed(at.GAME_TOOL_KEEP) is at.GAME_TOOL_KEEP
    assert "advanceGame" in at.GAME_TOOL_KEEP, "the static keep-set (and the lever-drift gate) are untouched"
