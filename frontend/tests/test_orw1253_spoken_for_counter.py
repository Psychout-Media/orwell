"""ORW-1253 - the game never speaks for the player: a COUNTER (never a cut) records when a shown reply appears to speak for the player, and no prompt block asks the narrator to stage the player's reaction. Roles only, invented lines."""
import importlib
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))

from src import player_voice_guard as pvg

MSG = "I ask Houseguest A how the day went."


def kinds(text, msg=MSG):
    return sorted({k for k, _ in pvg.spoken_for(text, msg)})


def test_a_line_the_player_never_typed_is_counted():
    assert kinds('You say, "Count me in, whatever it costs." Houseguest A grins.') == ["player-speech"]


def test_a_decision_the_player_never_made_is_counted():
    assert "decision" in kinds("You agree to the deal and shake on it.")


def test_a_gesture_the_player_never_typed_is_counted():
    assert kinds("You nod slowly and smile at Houseguest A.") == ["gesture"]


def test_an_inner_commitment_or_feeling_is_counted():
    assert kinds("You realize you want this alliance more than anything.") == ["inner"]
    assert kinds("You feel guilty about it.") == ["inner"]


def test_first_person_narration_is_counted():
    assert "first-person" in kinds("I lean back against the counter and nod.")


@pytest.mark.parametrize("text", [
    "You hear a door close down the hall.",
    "You feel the warm air from the vent on your neck.",
    "You see Houseguest A smile and look away.",
    "If you decide to stay, the couch is free.",
    "Whatever you say next, the room is listening.",
    "Do you agree with that?",
    'Houseguest A — "You said you would nod and smile, and you did." She laughs.',
    "You notice the clock over the stove.",
    "The kettle ticks. You can smell toast.",
])
def test_harmless_second_person_narration_is_not_counted(text):
    assert kinds(text) == []


def test_what_the_player_typed_is_not_counted():
    assert kinds("You nod at Houseguest A.", "I nod at Houseguest A.") == []
    assert kinds("You agree to the deal.", "Fine, I agree to the deal.") == []


def test_the_detector_never_alters_text_and_fails_open():
    assert pvg.spoken_for("", MSG) == []
    assert pvg.spoken_for("You nod.", "") == []


def test_counter_fires_in_the_real_stream_even_with_the_cut_off_and_is_silent_on_clean_replies(monkeypatch):
    _drive = importlib.import_module("test_orw408_sentence_rewrite")._drive
    from src import agent_loop as al
    live = {"started": True, "asleep": [], "daySchedule": {}}
    seen = []
    monkeypatch.setattr(al, "_note_belt", lambda owner, belt, n=1: seen.append((belt, n)))
    _drive(monkeypatch, rounds_scripts=[{"deltas": ["The kettle ticks. You hear a door close. "]}], state=live, flag="0", owner="sf-clean")
    assert not [b for b, _ in seen if b == "player-spoken-for"]
    monkeypatch.setenv("ORWELL_PLAYER_VOICE_GUARD", "0")
    emitted, _, _, _ = _drive(monkeypatch, rounds_scripts=[{"deltas": ["The kettle ticks. ", "You nod slowly and smile. ", "Houseguest A waits. "]}], state=live, flag="0", owner="sf-hit")
    assert "You nod slowly" in emitted  # a counter never deletes
    assert sum(n for b, n in seen if b == "player-spoken-for") == 1


def test_the_ceremony_steer_does_not_ask_for_the_players_reaction():
    from src import agent_loop as al
    steer = al._ceremony_narration_steer("nomination", "")
    assert "player's reaction" not in steer
