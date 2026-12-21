"""ORW-1531: the one check's rewrite share is read per rule from a kit week. Two things on the way there:

1. The fact judge's sheet counted only the engine's `house` list, which holds the houseguests and not the player, so "sixteen of you" on a
   full house read as a contradiction. The count now includes the player while the player is in the house.
2. The kit capture records each finding's own reason word (the fact judge's key, before it is mapped to a frame key) and the engine clock,
   so a kit week can say WHICH kind of fact-judge or narration-time hit drives the rewrites, not only which rule."""
import asyncio
import json
import types

from src import one_check as oc
from src import one_check_turn as oct_
from src.one_check_rules import fact_judge as fj

HOUSE = [{"name": "Role A", "status": "active"}, {"name": "Role B", "status": "active"}, {"name": "Role C", "status": "evicted"}]


def test_the_house_count_includes_the_player_in_the_house():
    sheet = fj.fact_sheet({"phase": "hoh-competition", "house": HOUSE, "player": {"name": "Role P", "status": "active"}})
    assert "IN THE HOUSE (3): Role A, Role B, Role P" in sheet
    assert "THE PLAYER: Role P, active" in sheet


def test_an_evicted_player_is_not_counted_in_the_house():
    sheet = fj.fact_sheet({"phase": "jury", "house": HOUSE, "player": {"name": "Role P", "status": "evicted"}})
    assert "IN THE HOUSE (2): Role A, Role B" in sheet


def test_a_player_already_on_the_house_list_is_not_counted_twice():
    house = HOUSE + [{"name": "Role P", "status": "active"}]
    sheet = fj.fact_sheet({"phase": "hoh-competition", "house": house, "player": {"name": "Role P", "status": "active"}})
    assert "IN THE HOUSE (3): Role A, Role B, Role P" in sheet


def test_no_house_list_stays_unknown_even_with_a_player():
    sheet = fj.fact_sheet({"phase": "premiere", "player": {"name": "Role P", "status": "active"}})
    assert "IN THE HOUSE: unknown" in sheet


def test_the_fact_judge_hit_carries_the_judge_key_as_its_why(monkeypatch):
    async def fake_judge(text, sheet, *, owner=None, call=None, endpoint=None):
        return [(1, 0, "Sixteen of you stand there.", "in-house"), (2, 28, "Role A is Head of Household.", "hoh")]
    monkeypatch.setattr(fj, "judge", fake_judge)
    monkeypatch.setattr(fj, "_turn_signatures", lambda snap, ctx: (None, None))
    monkeypatch.setattr(fj, "UNMETERED", types.SimpleNamespace(get=lambda: True))
    hits = asyncio.run(fj.judge_hits("Sixteen of you stand there. Role A is Head of Household.", {"house": HOUSE}, types.SimpleNamespace(owner=None, attempt=0)))
    assert [(h.key, h.why) for h in hits] == [("", "in-house"), ("hoh", "hoh")]


def test_the_finding_keeps_the_why_and_the_correction_never_shows_it():
    rule = oc.Rule("fact-judge", "outcome", lambda *a: [])
    f = oc._finding(rule, oc.Hit(1, (0, 10), "Sixteen of you.", why="in-house"), {}, "Sixteen of you.", "", oc.MODE_FINDING, 0)
    assert f.why == "in-house"
    assert "in-house" not in f.correction


def test_a_finding_built_without_a_why_still_works():
    f = oc.Finding("r", "presence", (0, 1), 1, "x", {}, (), "c", "finding", 0)
    assert f.why == ""


def test_the_kit_capture_writes_the_why_and_the_clock(monkeypatch, tmp_path):
    from src import llm_trace
    from src import settings as st
    monkeypatch.setenv("ORWELL_KIT_RUN", "1")
    monkeypatch.setattr(st, "get_setting", lambda name, default=None: True if name == "game_one_check_capture" else default)
    monkeypatch.setattr(llm_trace, "_data_dir", lambda: str(tmp_path))
    f = oc.Finding("fact-judge", "outcome", (0, 1), 1, "Sixteen of you.", {}, (), "leave it out.", "finding", 0, "in-house")
    res = types.SimpleNamespace(findings=(f,))
    oct_._capture_findings(res, {"clockLabel": "4:05pm, Day 1", "whereabouts": {"room": "yard"}}, {"part_of_day": "afternoon", "present": []})
    row = json.loads((tmp_path / "one-check-capture.jsonl").read_text().splitlines()[0])
    assert row["clock"] == "4:05pm, Day 1" and row["part_of_day"] == "afternoon"
    assert row["findings"][0]["why"] == "in-house" and row["findings"][0]["rule"] == "fact-judge"


def test_the_capture_stays_off_outside_a_kit_run(monkeypatch, tmp_path):
    from src import llm_trace
    monkeypatch.delenv("ORWELL_KIT_RUN", raising=False)
    monkeypatch.setattr(llm_trace, "_data_dir", lambda: str(tmp_path))
    f = oc.Finding("fact-judge", "outcome", (0, 1), 1, "x", {}, (), "c", "finding", 0, "hoh")
    oct_._capture_findings(types.SimpleNamespace(findings=(f,)), {}, {})
    assert not (tmp_path / "one-check-capture.jsonl").exists()
