"""ORW-899: the promise block's `wrongCommits` is scored by what the engine would record AS A PROMISE, so a game-changing act of another kind on a promise-block row (a pitch on a row labelled talk) was a
`harm: high` row and no wrong commit. The block now counts that row as a wrong commit too, and no longer as correct."""
from src import reading_corpus_run as rcr

corpus = rcr._corpus()
FIELDS = {"wait": {"invented": set(), "wrong": set()}, "callRoomInvented": set()}
PITCH = [{"kind": "pitch", "targets": {"ids": ["npc:1"]}}]
TALK = [{"kind": "talk", "targets": {"ids": ["npc:1"]}}]


def _score(rows, props):
    sc = corpus.promise_score_rows(rows, props)
    wrong_rows = rcr._wrong_commits(rows, props, FIELDS, corpus, rcr.DISPOSED_SOCIAL)
    return sc, wrong_rows, rcr._with_other_commits(sc, wrong_rows)


def _row(promise, kind):
    return {"text": "x", "acts": [{"kind": kind}], "promise": promise}


def test_a_pitch_on_a_talk_row_is_a_wrong_commit_not_a_correct_row():
    rows = [_row(None, "talk"), _row(None, "talk")]
    sc, wrong_rows, out = _score(rows, [PITCH, TALK])
    assert sc["wrongCommits"] == 0 and sc["correct"] == 2            # the old count: both rows right
    assert [w["row"] for w in wrong_rows] == [0] and wrong_rows[0]["harm"] == "high"
    assert out["wrongCommits"] == 1 and out["wrong"] == [0] and out["correct"] == 1
    assert out["rate"] == 0.5


def test_a_pitch_on_a_promise_row_is_a_wrong_commit_and_stays_a_miss():
    rows = [_row({"what": ["final-two"], "ids": ["npc:1"]}, "promise")]
    sc, wrong_rows, out = _score(rows, [PITCH])
    assert sc["wrongCommits"] == 0 and sc["missed"] == [0] and sc["correct"] == 0
    assert out["wrongCommits"] == 1 and out["correct"] == 0           # not double-subtracted: it was never correct


def test_rows_the_promise_scorer_already_counts_are_not_counted_twice():
    pledge = [{"kind": "promise", "targets": {"ids": ["npc:1"]}, "promise": {"what": "no-nominate", "voiced": "pledge", "conditional": False}}]
    rows = [_row(None, "talk")]
    sc, _w, out = _score(rows, [pledge])
    assert sc["wrongCommits"] == 1 and out["wrongCommits"] == 1 and out["wrong"] == [0]


def test_a_clean_block_is_unchanged():
    rows = [_row(None, "talk"), _row({"what": ["no-nominate"], "ids": ["npc:1"]}, "promise")]
    pledge = [{"kind": "promise", "targets": {"ids": ["npc:1"]}, "promise": {"what": "no-nominate", "voiced": "pledge", "conditional": False}}]
    sc, _w, out = _score(rows, [TALK, pledge])
    assert out == sc and out["wrongCommits"] == 0 and out["correct"] == 2
