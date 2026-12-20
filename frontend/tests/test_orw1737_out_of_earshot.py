"""ORW-1737: a houseguest in the player's room but out of earshot (the far end of a big room) is flagged by the presence wall when they SPEAK. The one-check listed them as plainly present, so the rewrite was told they are here and kept their words. The correction now says they cannot be heard."""
import asyncio

from src import one_check

A, B, C = "Role Alpha", "Role Bravo", "Role Charlie"
SNAP = {"whereabouts": {"room": "backyard", "present": [{"id": "npc:1", "name": A}, {"id": "npc:2", "name": B, "outOfEarshot": True}, {"id": "npc:3", "name": C}]},
        "timeOfDay": "afternoon", "house": [{"name": n, "status": "active"} for n in (A, B, C)]}


def test_the_snapshot_names_who_is_out_of_earshot_and_still_lists_them_present():
    f = one_check.snapshot_facts(SNAP)
    assert f["out_of_earshot"] == [B] and B in f["present"]


def test_no_one_out_of_earshot_adds_no_key():
    snap = {"whereabouts": {"room": "backyard", "present": [{"id": "npc:1", "name": A}]}}
    assert "out_of_earshot" not in one_check.snapshot_facts(snap)


def test_the_correction_for_a_far_speaker_says_nobody_can_hear_them():
    f = one_check.snapshot_facts(SNAP)
    c = one_check.build_correction("presence", f, 1, B)
    assert B in c and "out of earshot" in c and "cannot be heard" in c and A in c and C in c   # who CAN be heard is named
    assert f"{B} is not here" not in c


def test_the_presence_rule_keeps_the_far_speaker_as_the_subject():
    from src.one_check_rules import presence
    snap = {**SNAP}

    class Ctx:
        owner = "oe-1"
        alt_state = None
    text = f'{A} watches the wheel.\n\n@[{B}] — "Spin it again." She calls it from the far end of the yard.'
    hits = asyncio.run(presence.presence_hits(text, snap, Ctx()))
    assert hits and all(h.subject == B for h in hits if B in h.sentence)
