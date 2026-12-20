"""ORW-1766: a crowning claim naming a finalist, while the finale is still being read (not finished), is a finding of the one check. Boundary: the rule through the real registry. Roles only."""
from src import one_check
from src.one_check_rules import finale_crown as fc

HOUSE = [{"name": "Ana Reed", "status": "active"}, {"name": "Bo Lane", "status": "active"}, {"name": "Cy Moss", "status": "evicted"}]


def _snap(**kw):
    return dict({"phase": "finale", "finished": False, "house": HOUSE}, **kw)


def test_won_the_season_before_the_board_is_finished_is_a_hit():
    assert fc.finale_crown_hits("The sixth vote lands. Ana Reed has won the season.", _snap(), None)
    assert fc.finale_crown_hits("Bo Lane is crowned the winner of Big Brother.", _snap(phase="final-eviction"), None)


def test_the_same_claim_once_the_season_is_finished_is_not():
    assert fc.finale_crown_hits("Ana Reed won the season.", _snap(finished=True), None) == []


def test_not_a_finale_phase_or_no_finalist_named_or_a_hypothetical_is_not():
    assert fc.finale_crown_hits("Ana Reed won the season.", _snap(phase="house"), None) == []
    assert fc.finale_crown_hits("Someone has won the season.", _snap(), None) == []
    assert fc.finale_crown_hits("If Ana Reed wins the season, the room erupts.", _snap(), None) == []
    assert fc.finale_crown_hits("Cy Moss won the season in a dream.", _snap(), None) == []  # not a finalist (out of the house)


def test_the_vote_being_read_is_not_a_crowning():
    assert fc.finale_crown_hits("The sixth vote is read: Ana Reed. The count stands at four to two.", _snap(), None) == []


def test_the_rule_is_registered_as_a_finding():
    one_check.reset_registry()
    from src.one_check_rules import register_all
    register_all()
    assert fc.RULE in one_check.registered_rules() and one_check.rule_mode(fc.RULE) == one_check.MODE_FINDING


def test_a_first_name_counts_but_a_word_that_contains_a_name_does_not():
    assert fc.finale_crown_hits("Ana wins the season!", _snap(), None)
    assert fc.finale_crown_hits("Both of them hold their breath; someone has won the season.", _snap(), None) == []  # "Bo" inside "Both"
    assert fc.finale_crown_hits("Ana Reed, who won the season's final HOH, watches the votes.", _snap(), None) == []
