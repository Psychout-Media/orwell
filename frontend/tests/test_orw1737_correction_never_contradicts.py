"""ORW-1737: a presence correction never says someone "is not here" while listing them among the people who are. The 2026-12-20 kit capture showed
two such corrections in one reply (the same two findings on the first check and on both re-checks), so the rewrite model was told two opposite things and the reply fell to the plain line."""
from src import one_check

A, B, C = "Role Alpha", "Role Bravo", "Role Charlie"
SNAP = {"whereabouts": {"room": "backyard", "present": [{"id": "npc:1", "name": A}, {"id": "npc:2", "name": B}, {"id": "npc:3", "name": C}]}, "timeOfDay": "afternoon"}


def test_a_subject_who_is_listed_present_is_not_called_absent():
    f = one_check.snapshot_facts(SNAP)
    c = one_check.build_correction("presence", f, 1, B)
    assert f"{B} is not here" not in c
    assert A in c and B in c and C in c                      # it still says who is in the room


def test_a_subject_who_is_really_absent_is_still_named_absent():
    f = one_check.snapshot_facts(SNAP)
    c = one_check.build_correction("presence", f, 1, "Role Delta")
    assert "Role Delta is not here" in c
