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


_WA = {"room": "kitchen", "present": [{"name": "Ana"}], "counts": {"room": 2, "others": 1, "house": 16}}


def test_review_the_front_end_roster_line_counts_nobody_outside_during_entrances():
    during = ch._whereabouts_barrier_directive(_WA, entrance_stage="entrances")
    assert during and "In the house" not in during and "people remain" not in during
    assert "In this room: 2 people" in during  # the room count stays
    for stage in (None, "toast", "tour", "done"):
        assert "In the house: 16 people remain, you included." in ch._whereabouts_barrier_directive(_WA, entrance_stage=stage)


def test_review_the_headcount_reground_does_not_restate_the_whole_house_during_entrances():
    c = ch._engine_counts_of(_WA)
    claim = type("C", (), {"kind": "house", "text": "all sixteen", "n": 16})()
    assert "In the house" not in ch._engine_count_directive(claim, c, entrances=True)
    assert "In the house: 16 people remain" in ch._engine_count_directive(claim, c)
