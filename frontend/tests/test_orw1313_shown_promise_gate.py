"""ORW-1313: the shown-promise gate's own rules (src/shown_promise_gate.py). Invented ids."""
import asyncio

import pytest

from src import orwell_engine as oe
from src import shown_promise_gate as spg


@pytest.fixture(autouse=True)
def _gate(monkeypatch):
    spg.reset_for_tests()
    monkeypatch.setattr(spg, "_check_on", lambda: True)
    writes: list = []

    async def rha(from_id, kind, with_ids=None, user=None):
        writes.append((from_id, kind, with_ids))
        return {"accepted": True}
    monkeypatch.setattr(oe, "record_held_assurance", rha)
    yield writes
    spg.reset_for_tests()


def test_only_a_houseguests_assurance_is_held_and_only_with_the_check_on(monkeypatch):
    assert spg.hold("o", {"kind": "vote"}) is False, "the player's own assurance is never held"
    assert spg.hold("o", None) is False
    assert spg.hold("o", {"kind": "vote", "from": "npc:1"}, ["npc:1"]) is True
    monkeypatch.setattr(spg, "_check_on", lambda: False)
    assert spg.hold("o2", {"kind": "vote", "from": "npc:1"}) is False


def test_a_pass_writes_each_held_assurance_once(_gate):
    spg.hold("o", {"kind": "vote", "from": "npc:1"}, ["npc:1", "npc:2"])
    asyncio.run(spg.settle("o", "pass"))
    asyncio.run(spg.settle("o", "pass"))
    assert _gate == [("npc:1", "vote", ["npc:1", "npc:2"])]
    assert spg.skip_by("o", {"npc:1"}) == {"npc:1"}, "written: the back-fill stays stood down"


@pytest.mark.parametrize("result", ["rewritten", "plain", "pause", "error"])
def test_any_other_verdict_drops_it_and_frees_the_houseguest_for_the_back_fill(_gate, result):
    spg.hold("o", {"kind": "loyal", "from": "npc:1"})
    asyncio.run(spg.settle("o", result))
    assert _gate == []
    assert spg.skip_by("o", {"npc:1", "npc:5"}) == {"npc:5"}
    assert spg.skip_by("o", {"npc:1"}) == {"npc:1"}, "the record is for one turn only"


def test_a_hold_no_verdict_settled_is_left_to_the_back_fill_never_written_later(_gate):
    spg.hold("o", {"kind": "vote", "from": "npc:1"})
    assert spg.skip_by("o", {"npc:1"}) == set(), "the check did not run: the shown reply decides"
    asyncio.run(spg.settle("o", "pass"))
    assert _gate == [] and spg.counts()["unsettled"] == 1


def test_a_stale_hold_is_never_applied_to_a_later_turn(_gate, monkeypatch):
    spg.hold("o", {"kind": "vote", "from": "npc:1"})
    spg._HELD["o"][0]["at"] -= spg.HOLD_MAX_AGE_S + 1
    asyncio.run(spg.settle("o", "pass"))
    assert _gate == [] and spg.counts()["stale"] == 1


def test_the_check_failing_drops_the_hold(_gate, monkeypatch):
    from src import one_check_turn as oct_

    async def boom(*a, **k):
        raise RuntimeError("judge down")
    monkeypatch.setattr(oct_, "_check_turn", boom)
    spg.hold("o", {"kind": "vote", "from": "npc:1"})
    with pytest.raises(RuntimeError):
        asyncio.run(oct_.check_turn("o", "draft", messages=[], rewrite=None))
    assert _gate == [] and spg.skip_by("o", {"npc:1"}) == set()


def test_an_engine_refusal_is_counted_never_raised(monkeypatch):
    async def refuse(*a, **k):
        return {"accepted": False, "reason": "not-here"}
    monkeypatch.setattr(oe, "record_held_assurance", refuse)
    spg.hold("o", {"kind": "vote", "from": "npc:1"})
    asyncio.run(spg.settle("o", "pass"))
    assert spg.counts()["refused"] == 1
