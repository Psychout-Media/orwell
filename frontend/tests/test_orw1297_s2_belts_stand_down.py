"""ORW-1297 (TC-3.9) slice 2 pins: with world first (the schedule) ON the narrator-advance belts stand down; OFF everything is as before. Roles only."""
import importlib
import re
import pathlib

importlib.import_module("src.agent_tools")
al = importlib.import_module("src.agent_loop")
SRC = pathlib.Path(al.__file__).read_text(encoding="utf-8")


def test_release_on_the_schedule_owns_the_advance(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    assert al._schedule_owns_advance() is True


def test_release_off_unchanged(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "0")
    assert al._schedule_owns_advance() is False


def test_every_advance_belt_is_gated_on_the_one_predicate():
    """On: no stall nudge / silent commit / overseer force (all ride _want_advance), no #1154 advanceGame wire force, no S1b force. Each site reads the predicate."""
    assert re.search(r"if _want_advance and _schedule_owns_advance\(\):\s*\n\s*_want_advance = False", SRC), "the stall nudge, silent commit and overseer force ride _want_advance"
    assert re.search(r'_framed_required_lever == "advanceGame" and _schedule_owns_advance\(\)', SRC), "the #1154 wire force"
    assert re.search(r"_is_live_game and all_tool_schemas and not _schedule_owns_advance\(\)", SRC), "the S1b escalation force"
