"""Alone, "I look for someone to talk to" takes the player to where people are (12-08 dev day: they stayed put, the narrator walked them there in words and every line was cut)."""
from src import reading_dispose as rd

ROSTER = {"npc:1": "Alpha Role"}


def _wa(present=(), near=()):
    return {"room": "kitchen", "present": [{"id": i} for i in present], "nearby": [{"room": r, "present": [{"id": i} for i in p]} for r, p in near]}


def _acts(wa, ids=()):
    return rd.acts_from([{"kind": "search", "targets": {"ids": list(ids)}, "words": "look for someone"}], roster=ROSTER, here="kitchen", company=rd.company_room(wa))


def test_alone_they_go_to_the_fullest_room_next_door():
    wa = _wa(near=[("dining-room", ["npc:2"]), ("living-room", ["npc:1", "npc:3"]), ("backyard", [])])
    assert _acts(wa) == [("moveTo", {"room": "living-room"})]


def test_with_company_already_nobody_moves():
    assert _acts(_wa(present=["npc:1"], near=[("living-room", ["npc:3"])])) == []


def test_nobody_next_door_moves_nobody():
    assert _acts(_wa(near=[("living-room", [])])) == []


def test_a_named_search_is_unchanged():
    assert _acts(_wa(), ids=["npc:1"]) == [("search", {"who": "Alpha Role", "id": "npc:1"})]
