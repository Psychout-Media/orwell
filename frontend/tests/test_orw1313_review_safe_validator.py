"""ORW-1313 review: the back-fill's `safe` kind gets the same polarity checks as `vote`, and is only ever to the player."""
from src import agent_loop as al

ROSTER = {"a", "b"}


def _one(kind, line, about=None):
    return al._validate_voiced_promises([{"by": "a", "about": about, "kind": kind, "line": line}], ROSTER, set(), None)


def test_a_vow_to_vote_out_mislabelled_safe_is_refused():
    assert _one("safe", "I promise I'm voting you out") == []


def test_a_negated_vote_out_still_passes_as_safe():
    assert len(_one("safe", "I will not vote you out, you're safe with me")) == 1


def test_a_plain_safe_assurance_passes():
    assert _one("safe", "You're safe with me")[0]["about"] is None


def test_a_safe_assurance_naming_another_houseguest_is_refused_not_broadened():
    assert _one("safe", "You're safe with me", about="b") == []
