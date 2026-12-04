"""ORW-1364 (review of #3596): before the board has an outcome, "you were evicted" and "<name> won the veto" are stated outcomes and are cut; a denial, a question or a future about them is kept.
The shared claim patterns are not widened (the mid-week desync guard reads them too, where "won the veto yesterday" is an honest recap). Roles only; the sentences are invented."""
import importlib

import pytest

ch = importlib.import_module("routes.chat_helpers")
EMPTY = {"phase": "premiere", "hoh": None, "noms": [], "vetoHolder": None, "evicted": []}

CLAIMS = [
    ("You were evicted.", "EVICTION"),
    ("They say you were evicted?", "EVICTION"),
    ("Maybe you were evicted.", "EVICTION"),
    ("Dana won the veto.", "VETO"),
    ("She has won the veto!", "VETO"),
    ("You won the veto?", "VETO"),
]
NON_CLAIMS = [
    "Nobody was evicted.",
    "Nobody has been evicted yet.",
    "Has anyone won the veto?",
    "Who won the veto?",
    "If you win the veto we are safe.",
    "Nobody has won the veto yet.",
    "I wonder if you were evicted.",
]


@pytest.mark.parametrize("text,kind", CLAIMS)
def test_a_stated_outcome_with_an_empty_board_is_cut(text, kind):
    got = ch._unbacked_outcome_absent(text, EMPTY)
    assert got and kind in got.upper()


@pytest.mark.parametrize("text", NON_CLAIMS)
def test_a_denial_question_or_future_is_kept(text):
    assert ch._unbacked_outcome_absent(text, EMPTY) is None


def test_the_same_sentences_are_kept_once_the_board_has_the_outcome():
    live = dict(EMPTY, vetoHolder="x", evicted=["y"])
    for text, _ in CLAIMS:
        assert ch._unbacked_outcome_absent(text, live) is None


def test_the_shared_patterns_are_not_widened():
    assert not ch._CLAIM_VETO_WINNER_RE.search("Dana won the veto yesterday.")
    assert not ch._CLAIM_EVICTED_RE.search("You were evicted.")
