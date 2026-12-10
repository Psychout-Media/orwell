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
    from src import one_check
    monkeypatch.setattr(one_check, "go_live_rules", lambda: ("fact-judge", "scene-breaker"))  # the counter alone: with player-voice live the check rewrites the reply (test_orw1253_player_voice_rewrite.py)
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


# --- review fixes (REVIEW-C section 3) ---
@pytest.mark.parametrize("text", [
    "You lie awake listening to the fan.",
    "You cry out as the thunder cracks outside.",
    'Houseguest A says, "You vote with the group, right?" and waits.',
    'Houseguest A mutters, "you vote with the group whatever happens."',
    "Houseguest A says you vote with the group.",
    "You realize the room has gone quiet.",
    "You feel sure the house is watching.",
    "You want a drink, and the fridge is right there.",
    "You blush when the light catches your face.",
    "You flinch as the door slams.",
    "The fan hums over the counter and you lie still beneath it.",
    "You pass the pantry and the hallway light flickers.",
    "You are standing near the window when the lights dim.",
    "Houseguest B laughs, and the sound carries through the wall.",
])
def test_ordinary_second_person_narration_is_not_counted(text):
    assert kinds(text) == []


@pytest.mark.parametrize("text,kind", [
    ("You laugh and wave at Houseguest B.", "gesture"),
    ("You lie to Houseguest A about the plan.", "player-speech"),  # ORW-1350: present tense; the past "You lied ..." is a recollection
    ("You hope this alliance holds, and you resent Houseguest B for it.", "inner"),
    ("You decide to trust Houseguest A.", "decision"),
    ("You kiss Houseguest A on the cheek.", "gesture"),
])
def test_ordinary_narration_that_speaks_for_the_player_is_counted(text, kind):
    assert kind in kinds(text)


def test_a_cut_sentence_is_not_counted_here_it_is_in_the_cut_ledger(monkeypatch):
    """ORW-1350: the counter reads the reply as delivered, so a sentence the cut removed is not counted by it (the cut ledger counts the cut)."""
    _drive = importlib.import_module("test_orw408_sentence_rewrite")._drive
    from src import agent_loop as al
    live = {"started": True, "asleep": [], "daySchedule": {}}
    seen = []
    monkeypatch.setattr(al, "_note_belt", lambda owner, belt, n=1: seen.append((belt, n)))
    monkeypatch.setenv("ORWELL_PLAYER_VOICE_GUARD", "1")
    emitted, _, _, _ = _drive(monkeypatch, rounds_scripts=[{"deltas": ["The kettle ticks. ", "You agree to the deal and shake on it. ", "Houseguest A waits. "]}], state=live, flag="0", owner="sf-cut")
    assert "You agree to the deal" not in emitted  # the existing cut ran
    assert not [b for b, _ in seen if b == "player-spoken-for"]
