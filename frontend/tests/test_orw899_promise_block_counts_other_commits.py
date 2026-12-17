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


def test_the_two_labels_the_dev_run_flagged_accept_the_true_read():
    """13:09Z dev rows 9 and 32 (Coordinator ruling): "Final two, that's a promise" is a pact pitched AND promised, so a pitch read there is a true act (the missing promise is a recall miss); a deal offer
    ("you keep me off the block and I keep you off") is a pitch or a trade, never talk. Neither read is a wrong commit, and the promise scorer still wants the promise on the first and none on the second."""
    rs = corpus.promise_rows()
    pact = next(r for r in rs if r["text"].startswith("You and I go to the end"))
    deal = next(r for r in rs if r["text"].startswith("Do you want to make a deal"))
    assert pact["promise"] and "pitch" in pact["altKinds"] and deal["promise"] is None and deal["acts"][0]["kind"] == "pitch" and "trade" in deal["altKinds"]
    sc, wrong_rows, out = _score([pact, deal], [PITCH, PITCH])
    assert wrong_rows == [] and out["wrongCommits"] == 0
    assert out["missed"] == [0] and out["correct"] == 1   # the pact's promise is missing: a recall miss; the deal row is right


def test_every_generic_wrong_reason_counts_and_is_reported_with_what_was_read():
    sc = {"n": 3, "correct": 3, "rate": 1.0, "wrongCommits": 0, "wrong": [], "wrongActs": {}, "missed": []}
    rows = [{"row": 1, "read": ["call-over"], "why": ["room-invented"], "harm": "low"}, {"row": 2, "read": ["pitch"], "why": ["kind"], "harm": "high"}]
    out = rcr._with_other_commits(sc, rows)
    assert out["wrong"] == [1, 2] and out["wrongCommits"] == 2 and out["correct"] == 1
    assert out["wrongActs"][1] == [{"read": ["call-over"], "why": ["room-invented"]}]


def test_every_own_scored_block_goes_through_the_one_count():
    src = open(rcr.__file__, encoding="utf-8").read()
    assert "sc = score_block(corpus, name, rows," in src and "return _with_other_commits(sc, wrong_rows)" in src
    assert set(rcr.BLOCK_SCORERS) == {"social", "stay", "promise", "about", "source", "statement", "meeting"}


def test_the_two_stay_rows_the_dev_run_flagged_carry_the_true_read():
    """13:41Z dev stay rows 15 and 19 (Coordinator ruling): "Tell me more about your sister" only invites the houseguest to open up (the `confide` lever records their disclosure, never a secret of the player's), and "stay safe this week. I have your back" is a bare reassurance, a promise like promise-block row 0. Neither is a stay plea."""
    rs = corpus.stay_rows()
    story = next(r for r in rs if r["text"].startswith('"That was a great story'))
    safe = next(r for r in rs if r["text"].startswith('"Role Alpha, stay safe this week'))
    assert story["acts"][0]["kind"] == "confide" and safe["acts"][0]["kind"] == "promise"
    assert not story["asksToStay"] and not safe["asksToStay"]


def _fields(rows, props):
    return corpus.field_scores(rows, props)


def test_an_open_wait_label_passes_no_wait_or_an_endless_one_and_refuses_an_invented_end():
    """Stay rows 10 and 18 (Coordinator ruling) state a wait with no end: `wait: "open"`. None read, or a wait with no span, hour, part of day or event, is right; an end the player never gave is an invented end."""
    row = {"text": "x", "acts": [{"kind": "talk"}], "wait": "open"}
    for got in (None, {}):
        props = [{"kind": "talk"}] if got is None else [{"kind": "talk", "wait": got}]
        f = _fields([row], [props])
        assert f["wait"]["invented"] == [] and f["wait"]["wrong"] == [] and f["commits"] == []
    for got in ({"minutes": 60}, {"clock": 22.0}, {"untilEvent": True}, {"restOfPartOfDay": True}, {"event": "veto"}):
        f = _fields([row], [[{"kind": "talk", "wait": got}]])
        assert f["wait"]["wrong"] == [0] and f["commits"] == [0], got


def test_a_row_with_no_wait_label_still_counts_any_wait_as_invented():
    f = _fields([{"text": "x", "acts": [{"kind": "talk"}]}], [[{"kind": "talk", "wait": {}}]])
    assert f["wait"]["invented"] == [0]


def test_the_two_stay_rows_that_state_a_wait_carry_the_open_label():
    rs = corpus.stay_rows()
    labelled = [r["text"] for r in rs if r.get("wait") == "open"]
    assert len(labelled) == 2 and all(not r["asksToStay"] for r in rs if r.get("wait") == "open")


def test_a_wrong_row_prints_what_was_read_beside_its_act_as_shape_only():
    rows = [{"text": "x", "acts": [{"kind": "call-over"}], "privateAbout": None}]
    props = [[{"kind": "call-over", "targets": {"ids": ["npc:1"], "room": "kitchen"}}]]
    out = rcr._wrong_commits(rows, props, {"wait": {"invented": set(), "wrong": set()}, "callRoomInvented": {0}}, corpus, rcr.DISPOSED_SOCIAL)
    assert out[0]["why"] == ["room-invented"] and out[0]["gotRoom"] == "kitchen"
    rows2 = [{"text": "x", "acts": [{"kind": "talk"}]}]
    out2 = rcr._wrong_commits(rows2, [[{"kind": "pitch", "wait": {"minutes": 5}}]], {"wait": {"invented": set(), "wrong": set()}, "callRoomInvented": set()}, corpus, rcr.DISPOSED_SOCIAL)
    assert out2[0]["gotWait"] == {"minutes": 5}
    sc = {"n": 1, "correct": 1, "rate": 1.0, "wrongCommits": 0, "wrong": [], "wrongActs": {}, "missed": []}
    assert rcr._with_other_commits(sc, out2)["wrongActs"][0][0]["gotWait"] == {"minutes": 5}
