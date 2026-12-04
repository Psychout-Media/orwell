"""ORW-1249 one check S9: the round-end overclaim belt's own families are rules of the one check, in COUNT mode: a premiere-class outcome claim with no board state behind it
(`overclaim-absent`) and "you've met everyone" with houseguests still to meet (`overclaim-met`). The belt stands down only when the check judges every family it covers. Invented names."""
import asyncio

import pytest

import src.agent_tools  # noqa: F401  (import order: agent_tools before routes.chat_helpers)

OWNER = "o-s9"
PREMIERE = {"phase": "premiere", "hoh": None, "noms": [], "vetoHolder": None, "evicted": None, "finished": False}


@pytest.fixture(autouse=True)
def _clean():
    from src import one_check
    one_check.reset_registry()
    yield
    one_check.reset_registry()


def _check(text, monkeypatch, board=PREMIERE, snap=None):
    from src import one_check
    from src.one_check_rules import overclaim, scene
    overclaim.register()
    monkeypatch.setattr(scene, "live_signature", lambda s: board)
    ctx = one_check.CheckContext(OWNER, "game", reader=lambda o: dict(snap or {"phase": "premiere", "beatSeq": 2}))
    res = asyncio.run(one_check.run_check(ctx, text))
    assert ctx.reads == 1 and not res.findings
    return [(c.rule, c.sentence) for c in res.counted]


def test_both_rules_register_in_count_mode():
    from src import one_check
    from src.one_check_rules import overclaim, register_all
    register_all()
    assert all(one_check.rule_mode(r) == one_check.MODE_COUNT for r in overclaim.RULES)


def test_a_premiere_hoh_win_with_no_hoh_is_counted_and_a_hypothetical_is_not(monkeypatch):
    hits = _check("The yard is loud. Nova Quill just won Head of Household. If Nova wins HOH tomorrow, we are safe.", monkeypatch)
    assert hits == [("overclaim-absent", "Nova Quill just won Head of Household.")]


def test_an_hoh_that_exists_is_not_an_absence(monkeypatch):
    assert not _check("Nova Quill just won Head of Household.", monkeypatch, board=dict(PREMIERE, hoh="Nova Quill"))


def test_no_board_no_absence_hit(monkeypatch):
    assert not _check("Nova Quill just won Head of Household.", monkeypatch, board=None)


def test_met_everyone_is_counted_only_while_the_meet_list_has_houseguests_left(monkeypatch):
    t = "You've met everyone now. The lights dim."
    left = {"phase": "premiere", "beatSeq": 2, "premiere": {"remaining": [{"name": "Rook Vale"}]}}
    done = {"phase": "premiere", "beatSeq": 2, "premiere": {"remaining": []}}
    assert _check(t, monkeypatch, snap=left) == [("overclaim-met", "You've met everyone now.")]
    assert not _check(t, monkeypatch, snap=done)
    assert not _check(t, monkeypatch, snap={"phase": "hoh-competition", "beatSeq": 2})  # outside the premiere the engine sends no meet-list


def test_the_belt_stands_down_only_for_the_check_with_every_family_promoted():
    from pathlib import Path
    from src.one_check_rules import overclaim
    assert overclaim.BELT_RULES == ("outcome-claim", "overclaim-absent", "overclaim-met")
    src = Path(__file__).resolve().parents[1].joinpath("src", "agent_loop.py").read_text()
    assert "if _oc_on and all(_oc_defers(r) for r in _oc_belt.BELT_RULES):" in src
    assert "except _OcBeltDeferred:" in src
