"""ORW-735 (W2-11): a stripped ballot readout must not leave its ordinal label ("First ballot.") behind. Roles only."""
import pytest

from tests.test_orw715_ceremony_facts import _EVICTION_SIG, _balanced


@pytest.mark.parametrize("text", [
    '"First ballot."\n\n"A vote to evict Charlie Nominee."\n\n"Second ballot."\n\n"A vote to evict Delta Nominee."\n\nThe room is still.',
    '"First ballot. A vote to evict Charlie Nominee."\n\n"Second ballot. A vote to evict Delta Nominee."\n\nThe room is still.',
])
def test_a_stripped_ballot_readout_does_not_leave_its_ordinal_label_behind(text):
    """The ballots were read before the engine revealed any: the readout goes, and the bare `"First ballot."` that introduced each one goes with it (the player saw eleven labels and no ballots)."""
    from src import role_claims as rc
    kept, stripped, _ = rc.screen_role_units(text, _EVICTION_SIG, {"roles": set(), "ttl": 0})
    assert "ballot" not in kept.lower(), kept
    assert _balanced(kept) and "The room is still." in kept, kept
    pos = 0
    for u in stripped:  # every stripped piece is exact text of the original, in order (the raw-buffer mirror erases each whole)
        i = text.find(u["unit"], pos)
        assert i >= 0, u
        pos = i + len(u["unit"])


def test_an_ordinal_label_stays_once_the_engine_has_revealed_a_ballot():
    from src import role_claims as rc
    sig = dict(_EVICTION_SIG, evictionBallots=1)
    kept, _stripped, _ = rc.screen_role_units('"First ballot."\n\nThe room is still.', sig, {"roles": set(), "ttl": 0})
    assert "First ballot." in kept
