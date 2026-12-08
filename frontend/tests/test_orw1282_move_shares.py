"""ORW-1282 (TC-2.5 criterion 4): the engine moves' share by reason category, per finished game day, in the season accuracy report (counts only)."""
import asyncio

from src import orwell_accuracy_report as rep
from src import orwell_sync_ledger, world_first_turn

DAY = {"day": 3, "byCategory": {"routine-personality": 6, "scheme": 3, "show-pacing": 1}, "held": 2}


def test_settle_notes_the_finished_day(monkeypatch):
    from src import orwell_engine

    async def settle(mid, user=None):
        return {"snapshotId": "s1", "minutes": 5, "deferredApplied": 0,
                "moveDay": {**DAY, "byCategory": {**DAY["byCategory"], "not a category": 9, "scarcity": "x"}}}

    async def facts(sid, user=None):
        return None

    noted = []
    monkeypatch.setattr(orwell_engine, "settle_world", settle)
    monkeypatch.setattr(orwell_engine, "turn_facts", facts)
    monkeypatch.setattr(orwell_sync_ledger, "note_counter", lambda u, name, n=1: noted.append((name, n)))
    assert asyncio.run(world_first_turn.settle_for_turn("u1282", "sess", "m1")) == "s1"
    assert sorted(noted) == [("move-day:3:held", 2), ("move-day:3:routine-personality", 6),
                             ("move-day:3:scheme", 3), ("move-day:3:show-pacing", 1)]


def test_report_reads_each_day_once():
    row = {"counters": {"move-day:3:scheme": 3, "move-day:3:routine-personality": 6, "move-day:3:show-pacing": 1, "move-day:3:held": 2}}
    later = {"counters": {"move-day:4:scheme": 1, "move-day:4:routine-personality": 1}}
    r = rep.report_from_rows([row, dict(row), later])  # the same finished day arrives on every later turn
    assert r["moveSharesByDay"] == [
        {"day": 3, "moves": 10, "shares": {"routine-personality": 0.6, "scheme": 0.3, "show-pacing": 0.1}, "held": 2},
        {"day": 4, "moves": 2, "shares": {"routine-personality": 0.5, "scheme": 0.5}, "held": 0},
    ]
    line = rep.format_line("u", "s", r)
    assert "moves by reason: day 3 (10) routine-personality 60%, scheme 30%, show-pacing 10%, held 2; day 4 (2)" in line


def test_report_without_days_says_so():
    r = rep.report_from_rows([{"counters": {"move-day:x:scheme": 3, "move-day:3": 1}}])
    assert r["moveSharesByDay"] == []
    assert "moves by reason: not measured" in rep.format_line("u", "s", r)
