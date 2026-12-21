"""ORW-1310: the overseer's shadow count (the removal gate) must not count a propose-record verdict on a turn whose scene plan-commit or the reading already recorded. Invented ids only."""
import importlib
import pytest

ledger = importlib.import_module("src.orwell_sync_ledger")
U = "ov-nodouble-u"


@pytest.fixture(autouse=True)
def _clean(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, "LEDGER_PATH", tmp_path / "orwell_sync_ledger.json")
    ledger.clear(U)


def test_a_turn_with_no_scene_record_reads_false():
    assert ledger.scene_recorded_this_turn(U) is False


@pytest.mark.parametrize("counter", ledger.SCENE_RECORD_COUNTERS)
def test_either_path_alone_marks_the_scene_recorded(counter):
    ledger.note_counter(U, counter)
    assert ledger.scene_recorded_this_turn(U) is True


def test_both_paths_in_one_turn_still_one_true():
    ledger.note_counter(U, "plan-commit:recordInteraction")
    ledger.note_counter(U, "reading-commit:record-other")
    assert ledger.scene_recorded_this_turn(U) is True


def test_the_agent_loop_skip_uses_it():
    import inspect
    src = inspect.getsource(importlib.import_module("src.agent_loop"))
    assert '_ov_scene_done(owner)' in src and 'scene_recorded_this_turn as _ov_scene_done' in src and '"propose-record"' in src
