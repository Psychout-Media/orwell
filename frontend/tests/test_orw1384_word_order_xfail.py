"""ORW-1384: "the house voted <name> out" / "voted out <name>" is the same claim as "<name> was voted out": a finding when the board holds no such eviction, kept when it does (the roster
predicate, ORW-1382, on by default). The near misses are other votes in the same word order: the breaker makes a reply be rewritten, so none of them may be a finding. Invented names."""
import pytest

from test_one_check_scene import EVICTED, _sig, _verdict

CAUGHT_TODAY = "Ana Reed was voted out."
OTHER_ORDER = ["The house voted Ana Reed out.", "The house voted out Ana Reed.", "Tonight the house voted Ana Reed out of the house."]


def test_the_usual_word_order_is_a_finding_today():
    v = _verdict(CAUGHT_TODAY, _sig())
    assert [(c.fact_key, c.answered) for c in v] == [("evicted", True)]


@pytest.mark.parametrize("text", OTHER_ORDER)
def test_another_word_order_for_an_unannounced_eviction_is_a_finding(text, monkeypatch):
    monkeypatch.delenv("ORWELL_SCENE_ROSTER_CLAIMS", raising=False)  # as players get it
    v = _verdict(text, _sig())
    assert [(c.fact_key, c.answered) for c in v] == [("evicted", True)]


@pytest.mark.parametrize("text", [CAUGHT_TODAY, *OTHER_ORDER])
def test_the_same_sentence_is_kept_when_the_board_agrees(text):
    assert _verdict(text, _sig(**EVICTED)) == []


@pytest.mark.parametrize("text", OTHER_ORDER)
def test_the_other_word_orders_stay_dark_with_the_setting_off(text, monkeypatch):
    monkeypatch.setenv("ORWELL_SCENE_ROSTER_CLAIMS", "0")
    assert _verdict(text, _sig()) == []


MORE_OF_THE_SAME = [
    "The house has already voted out Ana Reed.",
    "The house voted Ana Reed out unanimously.",
    "The house voted Ana Reed out 2-0.",
    "The house voted Ana Reed out for good.",
    "The house voted Ana Reed out as the first evictee.",
    "The house voted Ana Reed out of the house unanimously.",
    "The house voted Ana Reed off.",
    "The house voted Ana Reed and Bo Lane out.",
]
OTHER_VOTES = [
    "The house voted Ana Reed the best cook.",
    "The house voted Ana Reed most likely to oversleep.",
    "Everyone voted Ana Reed funniest.",
    "The house voted Ana Reed captain.",
    "The house voted Ana Reed.",
    "The house voted Ana Reed and Bo Lane onto dish duty.",
    "The house voted Ana Reed off the couch.",
    "The house voted Ana Reed down.",
    "The house voted Ana Reed out of the kitchen.",
    "The house voted Ana Reed out of bed.",
    "The house voted out Ana Reed from the cooking rota.",
    "Everyone voted out Ana Reed for the next round of charades.",
    "The house voted out Ana Reed's pineapple pizza.",
    "The house evicted Ana Reed's ant colony.",
]


@pytest.mark.parametrize("text", MORE_OF_THE_SAME)
def test_the_other_word_order_with_its_usual_endings_is_a_finding(text):
    assert [(c.fact_key, c.answered) for c in _verdict(text, _sig())] == [("evicted", True)]


@pytest.mark.parametrize("text", OTHER_VOTES)
def test_another_vote_in_the_same_word_order_is_not_a_finding(text):
    assert _verdict(text, _sig()) == []
