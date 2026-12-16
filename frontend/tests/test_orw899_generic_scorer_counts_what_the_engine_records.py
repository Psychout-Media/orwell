"""ORW-899: the corpus' generic wrong-commit count (the `harm` split and `wrongCommitRows` of every block that is not scored by its own rule) treats a promise-kind act as a commit only when the engine would RECORD it
(the rule of `reading_dispose.dispose_promises`): a typed pledge, not a condition, said to someone. A promise-kind act with no typed pledge (a plea to stay read as a promise, a hedge, a condition) records nothing."""
from src import reading_corpus_run as rcr

PLEDGE = {"kind": "promise", "targets": {"ids": ["npc:1"]}, "promise": {"what": "no-nominate", "voiced": "pledge", "conditional": False}}


def test_a_typed_pledge_to_someone_still_counts_as_a_commit():
    assert rcr._would_commit(PLEDGE, rcr.DISPOSED_SOCIAL) is True


def test_a_promise_kind_act_that_records_nothing_is_no_commit():
    bare = {"kind": "promise", "targets": {"ids": ["npc:1"]}}  # a plea to stay read as a promise, no typed pledge
    cond = {**PLEDGE, "promise": {**PLEDGE["promise"], "conditional": True}}
    hedge = {**PLEDGE, "promise": {**PLEDGE["promise"], "voiced": "view"}}
    nobody = {**PLEDGE, "targets": {"ids": []}}
    for p in (bare, cond, hedge, nobody):
        assert rcr._would_commit(p, rcr.DISPOSED_SOCIAL) is False


def test_other_kinds_are_scored_as_before():
    assert rcr._would_commit({"kind": "pitch"}, rcr.DISPOSED_SOCIAL) is True
    assert rcr._would_commit({"kind": "talk"}, rcr.DISPOSED_SOCIAL) is False
