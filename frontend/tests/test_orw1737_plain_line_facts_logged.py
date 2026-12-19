"""ORW-1731 / ORW-1737: building a plain line logs which snapshot keys it had (names and counts only, never a houseguest name), so a bare 'It is morning.' can be traced to a missing present list."""
import logging
from src import one_check_turn as oct


def test_the_plain_line_logs_key_names_and_the_present_count_only(caplog):
    with caplog.at_level(logging.INFO, logger="src.one_check_turn"):
        line = oct._plain({"present": ["Alpha Person", "Beta Person"], "part_of_day": "morning", "asleep_here": ["Gamma Person"]}, ())
    msg = " ".join(r.getMessage() for r in caplog.records)
    assert "plain line facts" in msg and "present=2" in msg and "part_of_day" in msg
    assert "Alpha" not in msg and "Beta" not in msg and "Gamma" not in msg   # no name ever reaches the log
    assert line and "Alpha Person" in line   # the reply itself is unchanged


def test_a_snapshot_with_no_present_list_is_logged_as_absent(caplog):
    with caplog.at_level(logging.INFO, logger="src.one_check_turn"):
        line = oct._plain({"part_of_day": "morning"}, ())
    assert "present=absent" in " ".join(r.getMessage() for r in caplog.records)
    assert line == "It is morning."


def test_content_free_corrections_are_counted_by_rule_only():
    from src import one_check
    mk = lambda rule, corr: one_check.Finding(rule, "presence", (0, 1), 1, "x", {}, ("whereabouts",), corr, "finding", 0)
    free = one_check._content_free(1)
    found = [mk("presence-wall", free), mk("presence-wall", "the only people here with the player are A."), mk("fact-judge", free)]
    assert oct.content_free_by_rule(found) == {"presence-wall": 1, "fact-judge": 1}
