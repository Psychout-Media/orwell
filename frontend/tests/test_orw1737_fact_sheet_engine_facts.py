"""ORW-1737: the fact-judge's sheet carries the engine facts the narrator is given, so a correct sentence is not flagged as 'a result not announced': the staged competition's drops, the house head count and the part of the day."""
from src.one_check_rules import fact_judge as fj

SNAP = {"phase": "hoh-competition", "week": 1, "timeOfDay": "afternoon",
        "house": [{"name": "Role A", "status": "active"}, {"name": "Role B", "status": "active"}, {"name": "Role C", "status": "active"}, {"name": "Role D", "status": "evicted"}],
        "ceremony": {"hoh": None, "nominees": [], "competition": {"stillIn": [{"id": "npc:1", "name": "Role A"}, {"id": "npc:2", "name": "Role B"}], "out": [{"id": "npc:3", "name": "Role C"}]}}}


def test_the_staged_competition_drops_are_on_the_sheet():
    sheet = fj.fact_sheet(SNAP)
    assert "COMPETITION" in sheet and "still in: Role A, Role B" in sheet and "out so far: Role C" in sheet


def test_the_house_head_count_is_on_the_sheet():
    sheet = fj.fact_sheet(SNAP)
    assert "IN THE HOUSE (3): Role A, Role B, Role C" in sheet


def test_the_part_of_the_day_is_on_the_sheet():
    assert "PART OF THE DAY: afternoon" in fj.fact_sheet(SNAP)


def test_a_board_without_them_keeps_the_sheet_as_it_was():
    plain = {"phase": "nominations", "week": 1, "house": [{"name": "Role A", "status": "active"}], "ceremony": {"hoh": None, "nominees": []}}
    sheet = fj.fact_sheet(plain)
    assert "COMPETITION" not in sheet and "PART OF THE DAY" not in sheet and "IN THE HOUSE (1): Role A" in sheet
