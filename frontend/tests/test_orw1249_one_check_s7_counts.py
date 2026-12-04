"""ORW-1249 one check S7 (TC-4.1 counts): a stated headcount the engine contradicts is a rule of the one check. The rule calls the headcount wall in report mode with the check's snapshot (no
read, nothing dropped, ledgered or re-grounded); it enters in COUNT mode, and only a promoted rule takes the count away from the guard. Stubbed engine, invented names."""
import asyncio

import pytest

from test_orw205_headcount_guard import _view as _intros
from test_orw376_engine_counts import _wa

OWNER = "o-s7c"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    from routes import chat_helpers as ch
    from src import one_check, orwell_engine

    async def no_read(*a, **k):
        raise AssertionError("the check must not read the engine")
    for f in ("whereabouts", "premiere_intros", "get_game_state", "game_status"):
        monkeypatch.setattr(orwell_engine, f, no_read)
    one_check.reset_registry()
    ch._DESYNC_REGROUND.pop(ch._desync_key(OWNER), None)
    yield
    one_check.reset_registry()
    ch._DESYNC_REGROUND.pop(ch._desync_key(OWNER), None)


def _snap(wa=None, premiere=None):
    return {"phase": "social", "timeOfDay": "afternoon", "whereabouts": wa or _wa(others=3), "beatSeq": 2, **({"premiere": premiere} if premiere else {})}


def _check(text, snap, mode=None):
    from routes import chat_helpers as ch
    from src import guard_cuts, one_check
    from src.one_check_rules import counts
    counts.register()
    if mode:
        one_check.RULE_MODES[counts.RULE] = mode
    cuts0 = len(guard_cuts.take_turn_cuts(OWNER))
    ctx = one_check.CheckContext(OWNER, "game", reader=lambda o: snap)
    res = asyncio.run(one_check.run_check(ctx, text))
    assert ctx.reads == 1 and cuts0 == 0 and not guard_cuts.take_turn_cuts(OWNER)
    assert not ch._DESYNC_REGROUND.get(ch._desync_key(OWNER))  # nothing queued for the next turn
    return res


def test_registered_in_count_mode():
    from src import one_check
    from src.one_check_rules import counts, register_all
    register_all()
    assert one_check.rule_mode(counts.RULE) == one_check.MODE_COUNT


def test_a_room_count_the_engine_contradicts_is_counted_and_the_right_one_is_not():
    res = _check("There are three of us in here. Bo Lane laughs.", _snap())
    assert [c.rule for c in res.counted] == ["headcount-wall"] and res.counted[0].sentence == "There are three of us in here." and not res.findings
    assert not _check("The four of us sit down.", _snap()).counted


def test_promoted_it_is_a_finding_with_the_count_correction():
    from src import one_check
    res = _check("There are three of us in here.", _snap(), mode=one_check.MODE_FINDING)
    assert [f.rule for f in res.findings] == ["headcount-wall"] and res.findings[0].fact_kind == "count"


def test_a_premiere_headcount_reads_the_entrance_from_the_snapshot():
    prem = _intros(inside=8, total=16, player_inside=False)
    res = _check("Ten of the cast are in the house now.", _snap(premiere=prem))
    assert [c.rule for c in res.counted] == ["headcount-wall"]
    assert not _check("Eight of the cast are in the house now.", _snap(premiere=prem)).counted


def test_the_wall_called_without_a_snapshot_still_drops_and_reads(monkeypatch):
    from routes import chat_helpers as ch
    from src import orwell_engine

    async def w(user=None):
        return _wa(others=3)

    async def p(user=None):
        return None
    monkeypatch.setattr(orwell_engine, "whereabouts", w)
    monkeypatch.setattr(orwell_engine, "premiere_intros", p)
    assert asyncio.run(ch.screen_headcount_wall(OWNER, "All three of us. Fine.")) == " Fine."


def test_the_guard_skips_the_wall_only_for_a_promoted_rule_the_check_is_judging():
    from pathlib import Path
    src = Path(__file__).resolve().parents[1].joinpath("src", "agent_loop.py").read_text()
    assert 'not ((oc_report or _OC_REWRITE_PASS.get()) and _oc_defers("headcount-wall"))' in src
