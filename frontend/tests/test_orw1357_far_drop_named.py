"""ORW-1357 point 4: a scene whose participants were all seated out of earshot is logged under its real name and counted; what is recorded is unchanged."""
import logging

from src import fold_ledger
from tests.test_orw1167_earshot_confidence import _drive


def test_far_drop_is_logged_by_name_and_counted_and_recording_is_unchanged(monkeypatch, caplog):
    before = fold_ledger.far_drop_counts()
    with caplog.at_level(logging.INFO):
        ok, cap = _drive(monkeypatch, '{"withIds":["npc:11","npc:15"],"kind":"strategy","content":"the player confided a fear"}')
    assert ok is False and "with_ids" not in cap  # unchanged: nothing recorded in this lane
    lines = [r.getMessage() for r in caplog.records if fold_ledger.FAR_DROP_LOG_PREFIX in r.getMessage()]
    assert lines and "2 dropped" in lines[0] and "nobody left" in lines[0]
    after = fold_ledger.far_drop_counts()
    assert after["turns"] == before["turns"] + 1 and after["people"] == before["people"] + 2 and after["solo"] == before["solo"] + 1
    assert fold_ledger.consume_far_nobody("owner") is True  # the E22 guard names the cause, once
    assert fold_ledger.consume_far_nobody("owner") is False


def test_a_partial_far_drop_counts_the_people_but_not_a_solo_turn(monkeypatch, caplog):
    before = fold_ledger.far_drop_counts()
    ok, cap = _drive(monkeypatch, '{"withIds":["npc:12","npc:11"],"kind":"strategy","content":"the player confided a fear"}')
    assert ok is True and cap["with_ids"] == ["npc:12"]
    after = fold_ledger.far_drop_counts()
    assert after["people"] == before["people"] + 1 and after["solo"] == before["solo"]
