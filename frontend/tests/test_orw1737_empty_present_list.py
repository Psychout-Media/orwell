"""ORW-1731 / ORW-1737: a room with nobody else awake (present = []) is a FACT, not a missing list: the plain line says it, and the presence correction tells the rewrite who is (not) here."""
from src import one_check, one_check_turn as oct

SNAP = {"whereabouts": {"room": "bedroom-a", "present": []}, "timeOfDay": "morning", "asleep": [{"id": "npc:1", "name": "Sleeper One"}]}


def test_an_empty_present_list_survives_the_snapshot_projection():
    f = one_check.snapshot_facts(SNAP)
    assert f.get("present") == [] and f.get("present_count") == "0"


def test_the_plain_line_for_an_empty_room_names_the_empty_room():  # was just "It is morning." (ORW-1731)
    line = oct._plain(one_check.snapshot_facts(SNAP), ())
    assert line == "Nobody else is awake here with you right now. It is morning."


def test_the_presence_correction_says_nobody_else_is_awake_here():
    f = one_check.snapshot_facts(SNAP)
    c = one_check.build_correction("presence", f, 1, "Someone")
    assert "Someone is not here" in c and "nobody else" in c.lower() and "are ." not in c


def test_sleepers_in_the_house_do_not_make_the_line_claim_an_empty_room():
    """The snapshot's asleep list is the whole house, not this room: a roommate may sleep in the next bed. So the line says who is AWAKE, never that nobody is here, and never names or counts sleepers it cannot place."""
    line = oct._plain(one_check.snapshot_facts(SNAP), ())
    assert "awake" in line and "Nobody else is here" not in line and "Sleeper" not in line and "asleep" not in line
