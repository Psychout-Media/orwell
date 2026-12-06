"""ORW-1503: the process-global one-shot flags the reading and act-first paths leave per owner must not survive a test (the conftest fixture empties them).
Two tests in file order: the first leaves every flag set on purpose; the second must find them all empty."""
from src import act_first, reading_dispose


def test_a_test_may_leave_the_flags_set():
    reading_dispose._OTHER_RECORDED.add("u")
    reading_dispose._PITCH_DISPOSED.add("u")
    act_first.put_stash("u", {"outcome": "reading", "text": "", "done": [], "pending": [], "blocked": [], "notes": []})
    act_first.put_commit_memo("u", "m1", ["note"])
    assert reading_dispose.other_recorded("u") is True  # consumed here, so re-add to leave it set
    reading_dispose._OTHER_RECORDED.add("u")


def test_the_next_test_starts_with_none_of_them():
    assert reading_dispose.other_recorded("u") is False
    assert reading_dispose.pitch_disposed("u") is False
    assert act_first.take_stash("u") is None
    assert not act_first._COMMIT_MEMO
