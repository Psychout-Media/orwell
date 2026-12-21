"""ORW-408 / ORW-1679: the narrator wrote "the night wears on" at 6pm and "this afternoon" at night, though it is handed the part of the day every turn. The phrase list that caught it was
retired: the narration-time judge reads the meaning (stubbed here: the model reports the sentence numbers it reads as the wrong part of the day), the engine acts on its report with one rewrite,
and a quoted line is never sent to it. Roles only."""
import asyncio

import pytest

from src import one_check, predisplay_check as pc
from src.one_check_rules import narration_time as nt
from tests.test_orw1679_narration_time import _Call, _model, _settings


@pytest.fixture(autouse=True)
def _live(monkeypatch):
    one_check.reset_registry()
    nt.reset_stats()
    nt.register()
    _settings(monkeypatch, game_one_check=True, game_one_check_go_live_rules=[nt.RULE])  # ORW-1531: count-only by default; these pin it when named live
    yield
    one_check.reset_registry()
    nt.reset_stats()


def _run(text, band, early=False):
    snap = {"timeOfDay": band, "clockLabel": "6:50pm, Day 6", "beatSeq": 3, "earlyMorning": early}
    ctx = one_check.CheckContext("o-408", "game", reader=lambda o: snap)
    return asyncio.run(one_check.run_check(ctx, text, attempt=0))


@pytest.mark.parametrize("text,band", [
    ("The night wears on and the kitchen empties.", "evening"),
    ("It's late at night in the house now.", "afternoon"),
    ("Past midnight, the couch is quiet.", "morning"),
    ("The afternoon sun warms the deck.", "night"),
    ("This morning the house is slow to wake.", "late-night"),
])
def test_the_wrong_part_of_the_day_the_judge_reports_is_a_finding(monkeypatch, text, band):
    call = _Call(1)
    _model(monkeypatch, call)
    out = _run(text, band)
    assert call.bodies and band.replace("-", " ") in call.bodies[0]  # the judge is told the real part of the day
    assert len(out.findings) == 1 and out.findings[0].rule == nt.RULE


@pytest.mark.parametrize("text,band,early", [
    ("The night wears on.", "late-night", False),
    ("The small hours stretch out.", "morning", True),
    ("Earlier this morning the veto talk was loud.", "night", False),
    ("Tonight will be long.", "afternoon", False),
    ("The afternoon sun warms the deck.", "afternoon", False),
])
def test_nothing_the_judge_does_not_report_is_a_finding(monkeypatch, text, band, early):
    _model(monkeypatch, _Call())
    assert not _run(text, band, early).findings


def test_a_line_that_is_only_quoted_talk_never_reaches_the_judge(monkeypatch):
    call = _Call(1)
    _model(monkeypatch, call)
    assert not _run('"The night wears on, huh?"', "evening").findings and not call.bodies


def test_the_pre_display_check_no_longer_holds_a_part_of_day_phrase():
    assert pc.find_conflicts("The night wears on and the kitchen empties.", {"timeOfDay": "evening"}, zero_clocks=True) == []
    assert not hasattr(pc, "part_of_day_conflict")
