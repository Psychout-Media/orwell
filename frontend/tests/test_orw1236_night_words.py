"""ORW-1236 (live season 12-01): the narrator described night (black windows, "night has settled", "the light well has gone fully dark") for five premiere replies while the engine's part of the day was
still evening, and a houseguest said "eleven at night". The part-of-day check now catches the darkness wording in narration, and the clock rule catches "N at night". Roles only."""
import pytest

import asyncio

from src import one_check
from src.one_check_rules import narration_time as nt
from tests.test_orw1679_narration_time import _Call, _model, _settings
from src.zero_clocks import sentence_states_zero_clock_time_raw

pytestmark = [pytest.mark.usefixtures("non_game_text_routing")]

EVENING = {"timeOfDay": "evening", "clockLabel": "6:50pm, Day 6", "beatSeq": 3}
NIGHT = {"timeOfDay": "night", "clockLabel": "11:40pm, Day 6", "beatSeq": 3}


@pytest.fixture
def _judge(monkeypatch):
    one_check.reset_registry()
    nt.reset_stats()
    nt.register()
    _settings(monkeypatch, game_one_check=True, game_one_check_go_live_rules=[nt.RULE])  # ORW-1531: the rule is count-only by default; these pin how it reads when named live
    yield
    one_check.reset_registry()
    nt.reset_stats()


def _found(monkeypatch, sentence, state, reports):
    """Whether the narration-time judge's finding comes back (the model's reading is stubbed: `reports` says whether it calls the sentence the wrong part of the day)."""
    call = _Call(1) if reports else _Call()
    _model(monkeypatch, call)
    ctx = one_check.CheckContext("o-1236", "game", reader=lambda o: state)
    return bool(asyncio.run(one_check.run_check(ctx, sentence, attempt=0)).findings)


@pytest.mark.parametrize("sentence", [
    "Night has settled properly outside the glass, and the windows have gone black. ",
    "The light well has gone fully dark. ",
    "Night has fallen over the backyard. ",
    "Pitch black presses against the windows. ",
    "The windows are black now. ",
])
def test_darkness_wording_the_judge_reports_is_a_finding_while_the_engine_says_evening(_judge, monkeypatch, sentence):
    assert _found(monkeypatch, sentence, EVENING, True)


@pytest.mark.parametrize("sentence", [
    "The light well has gone fully dark. ",
    "Night has settled properly outside the glass. ",
])
def test_the_same_words_pass_when_the_engine_says_night(_judge, monkeypatch, sentence):
    assert not _found(monkeypatch, sentence, NIGHT, False)  # the judge is told it is night and reports nothing


@pytest.mark.parametrize("sentence", [
    "The room is dim and the lamp is low. ",
    "It was dark when she arrived. ",
    "Tomorrow night will settle everything. ",
    "The dusk light slants across the couch. ",
])
def test_ordinary_evening_wording_is_not_a_conflict(_judge, monkeypatch, sentence):
    assert not _found(monkeypatch, sentence, EVENING, False)


def test_quoted_talk_never_reaches_the_judge(_judge, monkeypatch):
    call = _Call(1)
    _model(monkeypatch, call)
    ctx = one_check.CheckContext("o-1236", "game", reader=lambda o: EVENING)
    assert not asyncio.run(one_check.run_check(ctx, '"Night has fallen on this house."', attempt=0)).findings and not call.bodies


@pytest.mark.parametrize("sentence", [
    "Closing deals at eleven at night is how this house works.",
    "It is eleven at night and the hallway is quiet.",
    "At ten at night the lights go low.",
])
def test_a_number_at_night_is_a_stated_clock(sentence):
    assert sentence_states_zero_clock_time_raw(sentence)


@pytest.mark.parametrize("sentence", [
    "No one at night wants to hear that.",
    "She is the one at night who keeps watch.",
    "When you're up at two at night, the house is yours.",
    "The cameras roll at night.",
])
def test_idiom_and_plain_night_wording_is_not_a_clock(sentence):
    assert not sentence_states_zero_clock_time_raw(sentence)
