"""ORW-1384: the scene breaker misses a true contradiction written in another word order. "<name> was voted out" with no eviction on the board is a finding; "the house voted <name> out"
(or "voted out <name>") is the same claim and is not. The fix belongs to the predicate rebuild (ORW-1382: roster plus a closed set of claim forms), not to a word-list patch, so the
must-catch cases are pinned here as strict xfail: when the rebuild lands they pass and the xfail must come off. The kept cases (the board agrees) hold today. Invented names."""
import pytest

from test_one_check_scene import EVICTED, _sig, _verdict

CAUGHT_TODAY = "Ana Reed was voted out."
OTHER_ORDER = ["The house voted Ana Reed out.", "The house voted out Ana Reed.", "Tonight the house voted Ana Reed out of the house."]


def test_the_usual_word_order_is_a_finding_today():
    v = _verdict(CAUGHT_TODAY, _sig())
    assert [(c.fact_key, c.answered) for c in v] == [("evicted", True)]


@pytest.mark.parametrize("text", OTHER_ORDER)
def test_another_word_order_for_an_unannounced_eviction_is_a_finding(text, monkeypatch):
    monkeypatch.setenv("ORWELL_SCENE_ROSTER_CLAIMS", "1")  # ORW-1382: the rebuilt predicate (roster + closed claim forms) catches every order; dark by default
    v = _verdict(text, _sig())
    assert [(c.fact_key, c.answered) for c in v] == [("evicted", True)]


@pytest.mark.parametrize("text", [CAUGHT_TODAY, *OTHER_ORDER])
def test_the_same_sentence_is_kept_when_the_board_agrees(text):
    assert _verdict(text, _sig(**EVICTED)) == []


@pytest.mark.parametrize("text", OTHER_ORDER)
def test_the_other_word_orders_stay_dark_without_the_setting(text, monkeypatch):
    monkeypatch.delenv("ORWELL_SCENE_ROSTER_CLAIMS", raising=False)
    assert _verdict(text, _sig()) == []
