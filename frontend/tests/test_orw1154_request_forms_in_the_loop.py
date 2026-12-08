"""ORW-1154 acceptance, the loop half (synthetic lines, same SHAPES as the four prod messages, none of their text): a polite request, a bare command and a drawn-out pleading request each
put the player to bed on the SAME turn: turnIn is forced on the wire before the narrator can write past it, on both a forcing model and a rejecter model, and a confused follow-up after an
unmet ask is the same ask. Complements test_orw1150_sleep_requests (which words count) and test_orw1154_bedtime_silent_holds (held/phantom-sleep). Stubbed model, no network. Roles only."""
import importlib

import pytest

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off")]

belt = importlib.import_module("test_orw310_bedtime_belt")

POLITE = "I would like to turn in for the night."
BARE = "Sleep now."
PLEADING = "I would like to go to sleep now... please... so tired..."
FOLLOWUP = "why am I still awake...? let me sleep..."


@pytest.fixture(autouse=True)
def _reading_call_off(monkeypatch):
    """ORW-1300: these tests script the narrator's own turn with a stub model, which is the reading-call-off (rollback) path."""
    monkeypatch.setenv("ORWELL_READING_CALL", "0")


@pytest.mark.parametrize("text", [POLITE, BARE, PLEADING])
def test_each_request_form_forces_turn_in_the_same_turn(monkeypatch, text):
    rounds, belts, forced, executed = belt._drive(
        monkeypatch, text=text, scripts=[{"calls": belt._TURN_IN_CALL}, {"deltas": ["The house goes quiet."]}], turn_in_result=belt._res("morning"))
    assert rounds[0]["tool_choice"] == belt.TURN_IN_FORCE, rounds[0]
    assert executed == ["turnIn"]
    assert belts.get("bedtime-turn-in") == 1


@pytest.mark.parametrize("text", [POLITE, BARE, PLEADING])
def test_a_rejecter_model_has_the_turn_in_run_directly_for_each_form(monkeypatch, text):
    rounds, belts, forced, executed = belt._drive(monkeypatch, text=text, model=belt.DEEPSEEK, turn_in_result=belt._res("morning"))
    assert executed == ["turnIn"]


def test_a_confused_follow_up_after_the_unmet_ask_is_put_to_bed_too(monkeypatch):
    from src import agent_loop as al
    al.note_bed_ask("orw310")
    try:
        rounds, belts, forced, executed = belt._drive(monkeypatch, text=FOLLOWUP, model=belt.DEEPSEEK, turn_in_result=belt._res("morning"))
        assert executed == ["turnIn"]
    finally:
        al.clear_bed_ask("orw310")
