"""ORW-1356: C3 plan-commit records the scene with the houseguest the line is spoken to, never one named only as its subject. Invented names; synthetic lines."""
import importlib

pc = importlib.import_module("src.plan_commit")
CAST = [{"id": "npc:1", "name": "Dana Park"}, {"id": "npc:2", "name": "Levi Stone"}, {"id": "npc:3", "name": "Maeve Ortiz"}]


def view(present=("npc:1", "npc:2")):
    people = [c for c in CAST if c["id"] in present]
    return {"present": people, "awake": [p["id"] for p in people], "asleep": [], "known": CAST, "rooms": ["kitchen", "living-room"],
            "room_names": None, "here": "kitchen", "prev": None, "pending": None, "earshot_out": [], "lock": None}


def plan(ids):
    return {"act": "talk", "scene": {"withIds": ids, "kind": "strategy", "content": "The player asked.", "feltMinutes": 5}, "moves": [], "press": None, "pledge": None}


def test_a_name_in_the_subject_slot_is_not_a_participant():
    v = pc.validate(plan(["npc:1", "npc:2"]), "Levi, what list is Dana on?", view())
    assert v["scene"]["withIds"] == ["npc:2"]


def test_the_model_naming_only_the_subject_is_corrected_to_the_one_spoken_to():
    v = pc.validate(plan(["npc:1"]), "Levi, what list is Dana on?", view())
    assert v["scene"]["withIds"] == ["npc:2"]


def test_a_subject_who_is_not_in_the_room_never_joins_the_scene():
    v = pc.validate(plan(["npc:2", "npc:3"]), "Levi, is Maeve on your list?", view())
    assert v["scene"]["withIds"] == ["npc:2"]


def test_control_a_vocative_name_still_records_a_scene_with_that_houseguest():
    v = pc.validate(plan(["npc:1"]), "Dana, what do you think?", view())
    assert v["scene"]["withIds"] == ["npc:1"]


def test_control_two_names_both_spoken_to_stay_a_group():
    v = pc.validate(plan(["npc:1", "npc:2"]), "Dana, Levi, what do you two think?", view())
    assert sorted(v["scene"]["withIds"]) == ["npc:1", "npc:2"]
