"""ORW-1244 (first slice): two statements in one prompt must not disagree. Roles only."""
import importlib

importlib.import_module("src.agent_tools")
ch = importlib.import_module("routes.chat_helpers")
agent_loop = importlib.import_module("src.agent_loop")


def test_item4_premiere_night_without_a_schedule_never_says_this_afternoon():
    low = ch._premiere_not_yet_steer().lower()
    assert "this afternoon" not in low
    assert "tomorrow afternoon" in low


def test_item5_premiere_note_after_the_toast_does_not_hold_arrivals_or_the_toast():
    before = ch._premiere_identity_note({"entrance": {"stage": "entrances"}}).lower()
    assert "as they arrive" in before and "champagne toast" in before
    for prem in ({"champagneCircle": "done"}, {"entrance": {"stage": "done"}}):
        after = ch._premiere_identity_note(prem).lower()
        assert "as they arrive" not in after and "champagne toast" not in after
        assert "greet" in after and "on file" in after


def test_item7_record_rule_does_not_demand_a_call_the_game_already_made():
    rule = " ".join(agent_loop.GAME_AGENT_PREAMBLE.split())
    assert "record real scenes with recordInteraction (once: a production note that says the game already recorded the scene is the record)" in rule
