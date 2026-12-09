"""ORW-1249 one check S8: role claims and the competition-repeat split are rules of the one check, in COUNT mode. The role rule calls the role screen's pure cores against the board built from
the check's snapshot; the comp-repeat rules read the ledger without changing it. A promoted rule makes its guard leave the text to the check; the verbatim half is a count only. Invented names."""
import asyncio

import pytest

from test_role_claim_guard import REAL_VETO, sig
from test_orw1182_comp_told_once import R1, STATE, _fresh

OWNER = "o-s8"


@pytest.fixture(autouse=True)
def _clean():
    from src import one_check
    one_check.reset_registry()
    yield
    one_check.reset_registry()


def _check(text, owner=OWNER, board=None, monkeypatch=None):
    from src import one_check
    from src.one_check_rules import roles, scene
    roles.register()
    if monkeypatch is not None:
        monkeypatch.setattr(scene, "live_signature", lambda snap: board)
    ctx = one_check.CheckContext(owner, "game", reader=lambda o: {"phase": "veto-competition", "beatSeq": 3})
    res = asyncio.run(one_check.run_check(ctx, text))
    assert ctx.reads == 1 and not res.findings
    return [(c.rule, c.sentence) for c in res.counted]


def test_all_three_rules_register_in_count_mode():
    from src import one_check
    from src.one_check_rules import register_all, roles
    register_all()
    assert all(one_check.rule_mode(r) == one_check.MODE_COUNT for r in roles.RULES)


def test_an_uncommitted_title_is_counted_and_a_committed_one_is_not(monkeypatch):
    hits = _check(REAL_VETO, board=sig(), monkeypatch=monkeypatch)
    assert [r for r, _ in hits] == ["role-claim"] and "Player Epsilon" in hits[0][1]
    assert not _check(REAL_VETO, board=sig(vetoHolderName="Player Epsilon"), monkeypatch=monkeypatch)


def test_no_board_no_role_hit(monkeypatch):
    assert not _check(REAL_VETO, board=None, monkeypatch=monkeypatch)


def test_a_told_exit_and_a_verbatim_repeat_are_two_rules_and_the_ledger_is_untouched():
    from src import orwell_comp_repeat as cr
    u = _fresh()
    cr.record_turn(u, R1, STATE)
    led = cr._LEDGERS[u]
    before = (set(led.told), [set(r) for r in led.recent], set(led.this_turn))
    first = R1.split(". ")[0].strip().rstrip(".") + "."
    hits = _check("Vanessa wobbles and falls out of the round again. " + first + " Kai laughs at the wall.", owner=u)
    rules = [r for r, _ in hits]
    assert "comp-repeat-fact" in rules and "Vanessa" in dict(hits)["comp-repeat-fact"]
    assert (set(led.told), [set(r) for r in led.recent], set(led.this_turn)) == before


def test_the_screen_leaves_each_half_to_the_check_only_when_asked():
    from src import orwell_comp_repeat as cr
    u = _fresh()
    cr.record_turn(u, R1, STATE)
    t = "Vanessa wobbles and falls out of the round again. Kai laughs at the wall."
    assert "Vanessa" not in cr.screen(u, t)[0]
    assert "Vanessa" in cr.screen(u, t, skip=("fact",))[0]
    assert "Vanessa" not in cr.screen(u, t, skip=("verbatim",))[0]


def test_the_guard_call_sites_defer_only_to_promoted_rules_the_check_is_judging():
    from pathlib import Path
    src = Path(__file__).resolve().parents[1].joinpath("src", "agent_loop.py").read_text()
    assert 'not ((oc_report or _OC_REWRITE_PASS.get()) and _oc_defers("role-claim"))' in src
    assert '("fact", "comp-repeat-fact"), ("verbatim", "comp-repeat-verbatim")) if _oc_judging and _oc_defers(r))' in src
    assert '_cr.screen(owner, screened, **({"skip": _cr_skip} if _cr_skip else {}), **({"rewrite": True} if _OC_REWRITE_PASS.get() else {}))' in src
