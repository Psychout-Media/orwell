"""ORW-1514: two presence gaps found in ORW-1512. (1) A contraction placement, "Bo's at the door" ("Bo is at the door"), was not read as presence, though "Bo Lane at the door"
is. Only the nearness prepositions count (at, by, beside, near, next to, against, behind, in front of, across from), never a room ("Bo's in the kitchen" reports where
they are elsewhere). (2) A possessive body part touching or turned to the player, "Bo Lane's hand rests on your shoulder", was not presence. A memory of it is not. "Bo's room"
stays not-present (ORW-1512). Invented names only."""
import asyncio

import pytest

import src.agent_tools  # noqa: F401
from test_a2_presence_wall import _house, _state
from routes import chat_helpers as ch

ANA, BO = "Ana Reed", "Bo Lane"
STATE = dict(_state("living-room", present=[ANA], house=_house(active=[ANA, BO])), beatSeq=3)


def _flagged(text: str) -> list:
    seen: list = []
    asyncio.run(ch.screen_presence_wall("o1514", text, state=STATE, report=seen))
    return [who for _, _, who, _ in seen]


@pytest.mark.parametrize("text", [
    "Bo's at the door, arms folded.",                  # the card's sentence
    f"{BO}'s hand rests on your shoulder.",            # the card's sentence
    "Bo's by his bed, waiting for you.",
    "Bo’s beside the fridge, arms crossed.",
    f"{BO}'s eyes narrow at you.",
    f"{BO}'s fingers brush against your arm.",
])
def test_the_two_gaps_are_presence(text):
    assert _flagged(text) == [BO]


@pytest.mark.parametrize("text", [
    "Bo's room stands open down the hall.",            # ORW-1512 stays
    f"{ANA} glances up the stairs, where {BO}'s HOH room stands open to the house.",
    "Bo's in the kitchen, Ana says.",                  # a report of where he is, not a placement in your room
    "Bo's in the yard with the others.",
    f"You remember {BO}'s hand on your shoulder last week.",
    f"{BO}'s hand-written note sits on your pillow.",
    f"{BO}'s eyes in the photo stare at you.",
    "Bo's on the block this week.",                    # game status, not a placement
    "Bo's at the pool with the others.",               # a house area: he is elsewhere
    f"{BO}'s hands shake as he packs, Ana tells you.",  # reported: "you" is past a comma, not what the hand touches
    f'{ANA} says, "Bo\'s at the door, waiting."',      # quoted speech never places anyone (the splitter drops the closing quote)
])
def test_a_room_a_report_a_memory_or_a_thing_is_not_presence(text):
    assert _flagged(text) == []
