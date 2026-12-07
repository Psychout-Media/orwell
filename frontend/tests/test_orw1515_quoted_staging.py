"""ORW-1515: the presence wall split 'Ana Reed says, "Bo Lane leans at the door, waiting."' into a sentence whose closing quote mark was cut off, and the staging matcher read the
unclosed quote as narration, so absent Bo Lane was "staged" by words Ana SAYS. A quote opened in the sentence and left open is speech to the end; a speaker line ('Bo Lane: "Hi',
'@[Bo Lane] — "Hi') still stages its speaker, and narration before the quote still counts. Invented names only."""
import asyncio

import pytest

import src.agent_tools  # noqa: F401
from test_a2_presence_wall import _house, _state
from routes import chat_helpers as ch

ANA, BO = "Ana Reed", "Bo Lane"
STATE = dict(_state("living-room", present=[ANA], house=_house(active=[ANA, BO])), beatSeq=3)


def _flagged(text: str) -> list:
    seen: list = []
    asyncio.run(ch.screen_presence_wall("o1515", text, state=STATE, report=seen))
    return [who for _, _, who, _ in seen]


@pytest.mark.parametrize("text", [
    f'{ANA} says, "{BO} leans at the door, waiting."',                 # the card's sentence
    f'{ANA} says, “{BO} leans at the door, waiting.”',       # curly quotes
    f'{ANA} shrugs. "{BO} sits by the pool all day. He never moves."',  # a two-sentence quote
    f'{ANA} laughs, "Bo\'s at the door again, I swear."',              # ORW-1514's contraction, quoted
])
def test_words_said_inside_a_quote_never_stage_the_absent_houseguest(text):
    assert _flagged(text) == []


@pytest.mark.parametrize("text", [
    f'{BO}: "Hey, you."',                                                # a speaker line stages its speaker
    f'@[{BO}] — "Hey, you."',
    f'{BO} leans on the counter. "{ANA} says hi."',                     # narration before the quote still counts
    f'{BO} leans on the counter and says, "Hey.',                        # an unclosed quote after a real staging
])
def test_a_speaker_line_and_narration_before_the_quote_still_stage(text):
    assert BO in _flagged(text)  # the wall may also drop the quote that follows a staged line (its floor carry): that entry is not this card's


@pytest.mark.parametrize("text,out", [
    ('Ana says, "Bo leans at the door, waiting.', 'Ana says, ""'),
    ('Ana says, “Bo leans at the door.', 'Ana says, ""'),
    ('Ana says, "Hi." Bo nods.', 'Ana says, "" Bo nods.'),
    ('Bo: "Hey', 'Bo: ""'),
    ('No quotes here.', 'No quotes here.'),
])
def test_an_unclosed_quote_is_speech_to_the_end(text, out):
    assert ch._narration_outside_quotes(text, unclosed_is_speech=True) == out


def test_other_readers_keep_the_old_reading_of_an_unclosed_quote():
    """Scope: only the staging check opts in; the floor carry blanks an open quote itself, and its reading is unchanged."""
    text = 'Ana says, "Bo leans at the door, waiting.'
    assert ch._narration_outside_quotes(text) == text
