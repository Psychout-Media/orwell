"""ORW-408: the narrator wrote "the night wears on" at 6pm and "this afternoon" at night, though it is handed the part of the day every turn. The pre-display check now holds that hard fact. Roles only."""
import pytest

from src import predisplay_check as pc


def _facts(text, tod, early=False):
    return pc.find_conflicts(text, {"timeOfDay": tod, "earlyMorning": early}, zero_clocks=True)


@pytest.mark.parametrize("text,tod", [
    ("The night wears on and the kitchen empties.", "evening"),
    ("It's late at night in the house now.", "afternoon"),
    ("Past midnight, the couch is quiet.", "morning"),
    ("The afternoon sun warms the deck.", "night"),
    ("This morning the house is slow to wake.", "late-night"),
])
def test_the_wrong_part_of_the_day_is_caught(text, tod):
    assert pc.FACT_PART_OF_DAY in _facts(text, tod), text


@pytest.mark.parametrize("text,tod,early", [
    ("The night wears on.", "late-night", False),
    ("The small hours stretch out.", "morning", True),
    ('A houseguest says, "The night wears on, huh?"', "evening", False),
    ("Earlier this morning the veto talk was loud.", "night", False),
    ("Tonight will be long.", "afternoon", False),
    ("The afternoon sun warms the deck.", "afternoon", False),
])
def test_nothing_else_is_flagged(text, tod, early):
    assert pc.FACT_PART_OF_DAY not in _facts(text, tod, early), text


def test_the_rewrite_is_told_the_real_part_of_day():
    hit = pc.conflict_details("The night wears on.", {"timeOfDay": "late-night"}, zero_clocks=True)
    assert hit == []
    (c,) = pc.conflict_details("The night wears on.", {"timeOfDay": "evening"}, zero_clocks=True)
    assert "evening" in pc._correction_line(c)


# ORW-1236: night described in the narration while the engine's part of the day was still evening ("Night has settled properly outside the glass", "the light well gone black").
@pytest.mark.parametrize("text", [
    "Night has settled properly outside the glass now, the light well gone black.",
    "Evening's gone blue outside the windows, the mossy light well gone dark, and the lamps are doing all the work.",
    "Night has fallen over the house and the lamps come on.",
    "The light well has gone fully dark beyond the glass.",
])
def test_night_described_at_an_engine_evening_is_caught(text):
    assert pc.FACT_PART_OF_DAY in _facts(text, "evening"), text


@pytest.mark.parametrize("text,tod", [
    ("Night has settled properly outside the glass now, the light well gone black.", "night"),
    ("Night has fallen over the house.", "late-night"),
    ("The light well has gone fully dark beyond the glass.", "night"),
    ('A houseguest says, "Night has fallen, huh?"', "evening"),
    ("Last night the light well went dark and nobody noticed.", "evening"),
    ("Her hair is dark and the room is dim as the evening settles.", "evening"),
    ("A dark sedan idles outside the gate.", "evening"),
])
def test_night_words_pass_when_true_or_not_describing_the_present(text, tod):
    assert pc.FACT_PART_OF_DAY not in _facts(text, tod), text
