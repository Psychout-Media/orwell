"""ORW-1236 (live season 12-01): the narrator described night (black windows, "night has settled", "the light well has gone fully dark") for five premiere replies while the engine's part of the day was
still evening, and a houseguest said "eleven at night". The part-of-day check now catches the darkness wording in narration, and the clock rule catches "N at night". Roles only."""
import pytest

from src.predisplay_check import FACT_PART_OF_DAY, conflict_details
from src.zero_clocks import sentence_states_zero_clock_time_raw

pytestmark = [pytest.mark.usefixtures("non_game_text_routing")]

EVENING = {"timeOfDay": "evening", "asleep": []}
NIGHT = {"timeOfDay": "night", "asleep": []}


def _facts(text, state):
    return [c.fact for c in conflict_details(text, state, zero_clocks=False)]


@pytest.mark.parametrize("sentence", [
    "Night has settled properly outside the glass, and the windows have gone black. ",
    "The light well has gone fully dark. ",
    "Night has fallen over the backyard. ",
    "Pitch black presses against the windows. ",
    "The windows are black now. ",
])
def test_darkness_wording_is_a_conflict_while_the_engine_says_evening(sentence):
    assert FACT_PART_OF_DAY in _facts(sentence, EVENING)


@pytest.mark.parametrize("sentence", [
    "The light well has gone fully dark. ",
    "Night has settled properly outside the glass. ",
])
def test_the_same_words_pass_when_the_engine_says_night(sentence):
    assert FACT_PART_OF_DAY not in _facts(sentence, NIGHT)


@pytest.mark.parametrize("sentence", [
    "The room is dim and the lamp is low. ",
    "It was dark when she arrived. ",
    'Jace says, "Night has fallen on this house." ',
    "Tomorrow night will settle everything. ",
    "The dusk light slants across the couch. ",
])
def test_ordinary_evening_wording_and_quoted_talk_are_not_a_conflict(sentence):
    assert FACT_PART_OF_DAY not in _facts(sentence, EVENING)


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
