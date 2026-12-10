"""ORW-1350: the "spoken for the player" counter counts what the narrator wrote for the player, and nothing else, once per turn from the delivered reply.

The sentences are the card's own invented examples ("A" and "B" stand for houseguests). Roles only."""
import importlib
import os
import sys

import pytest

pytestmark = pytest.mark.usefixtures("player_voice_count_only")  # ORW-1253: this file tests another layer (or the counter alone); player-voice stays count-only here

sys.path.insert(0, os.path.dirname(__file__))

from src import player_voice_guard as pvg

MSG = "I head over to the kitchen."


@pytest.mark.parametrize("text", [
    "You voted with the house last week, and the memory still stings A.",
    "You feel angry glances from the couch.",
    "You feel nervous energy humming through the room.",
    "You feel relieved sunlight on your face.",
    "You wave off the steam as the kettle whistles.",
    "You hug the wall to let A pass in the narrow hall.",
    "You laughed at B's joke earlier, A reminds the room.",
    "You wanted to see the backyard, so B points the way.",
    "You hope for sunshine today is what the forecast card says.",
    "The sound of B's sigh makes you wish the day away.",
])
def test_ordinary_second_person_sentences_are_not_counted(text):
    assert pvg.spoken_for(text, MSG) == []


@pytest.mark.parametrize("text", [
    "You lean in and kiss B on the cheek.",
    "You raise your hand and volunteer for the task.",
    "You tell B you are done with A.",
    "You apologize to A and mean it.",
    "You promise B your vote.",
    "You walk to the couch and sit down.",
])
def test_acts_written_for_the_player_are_counted(text):
    assert len(pvg.spoken_for(text, MSG)) == 1


def test_the_player_typing_the_act_makes_it_theirs():
    assert pvg.spoken_for("You walk to the couch and sit down.", "I walk to the couch and sit.") == []


def test_one_turn_is_counted_once_from_the_delivered_reply(monkeypatch):
    """A sentence split across streamed chunks is counted once, at the end of the turn, from the reply as delivered."""
    _drive = importlib.import_module("test_orw408_sentence_rewrite")._drive
    from src import agent_loop as al
    live = {"started": True, "asleep": [], "daySchedule": {}}
    seen = []
    monkeypatch.setattr(al, "_note_belt", lambda owner, belt, n=1: seen.append((belt, n)))
    monkeypatch.setenv("ORWELL_PLAYER_VOICE_GUARD", "0")
    _drive(monkeypatch, rounds_scripts=[{"deltas": ["The kettle ticks. You walk to the ", "couch and sit down. ", "Houseguest A waits. "]}], state=live, flag="0", owner="sf-once")
    assert [n for b, n in seen if b == "player-spoken-for"] == [1]


def test_the_counter_has_one_call_site_on_the_delivered_text():
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "agent_loop.py"), encoding="utf-8").read()
    assert src.count("_count_spoken_for(") == 2  # the definition and the one call
    assert "_count_spoken_for(_rje_sf(round_texts), owner, _pv_msg)" in src
