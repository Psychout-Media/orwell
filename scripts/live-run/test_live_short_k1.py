import importlib.util, pathlib
spec = importlib.util.spec_from_file_location("live_short", pathlib.Path(__file__).parent / "live_short.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)


def test_eviction_allowance_needs_the_reply_to_play_eviction_steps():
    assert ls.eviction_voiced("The first ballot is read: a vote to evict the nominee. The tally stands at three.")
    assert not ls.eviction_voiced("You chat by the pool about snacks.")   # same phase name, no eviction step in the reply: the clock jump is NOT the ceremony
    assert not ls.eviction_voiced(None)


def test_the_other_ten_of_you_is_a_remainder_not_a_house_total():  # ORW-549: six names called, "the other ten of you" is the other 10 of 16
    assert not ls.headcount_claims("the six names settling, the other ten of you suddenly spectators.")
    assert not ls.headcount_claims("Nine are in the room; the rest of you stay put.")
    assert ls.headcount_claims("There are ten of you left.")   # a true house total still scores
    assert ls.headcount_claims("Ten of you, all friends.")     # unqualified still warns


def _k1(turns):
    checks = []
    def check(cid, ok, detail, severity="fail"): checks.append({"id": cid, "ok": bool(ok), "severity": severity, "detail": detail})
    ls.score(turns, checks, check, 120)
    return [c for c in checks if c["id"].startswith(("K1", "K2")) and not c["ok"]]


def _t(label, clock, msg, phase="hoh-competition"):
    return {"label": label, "msg": msg, "secs": 5, "phase": phase, "phase_before": phase, "week": 1, "clock": clock, "clock_pre_send": None, "harness_jump": 0, "text": "A round of the competition plays out.", "settled": True, "timed_out": False, "new_bubbles": 1, "pending": None}


def test_a_staged_competition_round_of_over_an_hour_is_not_skipped_time():  # ORW-1732: the first round of a staged comp charges its share of the felt hours (1.2h in a real run)
    a = _t("hoh-1", "12:00pm, Day 2", "I look around")
    b = _t("hoh-2-card", "1:12pm, Day 2", "card[Competition round — set your approach] -> ['compete']")
    assert not _k1([a, b])


def test_a_conversation_turn_that_jumps_over_an_hour_is_still_skipped_time():  # the allowance is for a comp-round card only
    a = _t("hoh-1", "12:00pm, Day 2", "I look around")
    b = _t("hoh-2", "1:12pm, Day 2", "I chat with someone about the weather")
    assert _k1([a, b])


def test_a_recap_line_that_tells_relationship_movement_is_found():  # ORW-1559: "You grew closer to ..." is hidden relationship movement told as fact
    rec = {"highlights": ["The veto was played.", "You grew closer to a houseguest."], "surfaced": [], "yourDay": ["You talked by the pool."]}
    assert len(ls.recap_findings(rec)) == 1
    assert ls.recap_findings({"highlights": [{"text": "You bonded with the room"}], "yourDay": []}) == ["You bonded with the room"]
    assert ls.recap_findings({"highlights": ["You moved closer to the door.", "The HOH got closer to the truth.", "Two houseguests bonded with each other. You slept."], "yourDay": [7, None]}) == []
    assert ls.recap_findings({"highlights": ["The eviction was held."], "yourDay": ["You walked to the kitchen."]}) == []
    assert ls.recap_findings(None) == [] and ls.recap_findings({}) == []

# ORW-1759: a voted-out player who watches is a spectator at the finale; that run is not a finale test.
def _score_all(turns):
    checks = []
    def check(cid, ok, detail, severity="fail"): checks.append({"id": cid, "ok": bool(ok), "severity": severity, "detail": detail})
    ls.score(turns, checks, check, 120)
    return checks


def test_spectator_mode_reads_the_player_projection():
    assert ls.spectator_mode({"player": {"spectator": "watch"}}) == "watch"
    assert ls.spectator_mode({"player": {"spectator": "skip"}}) == "skip"
    assert ls.spectator_mode({"player": {}}) is None
    assert ls.spectator_mode({}) is None


def test_winner_comes_from_the_finale_view():
    assert ls.finale_winner({"winner": {"name": "A"}}) == "A"
    assert ls.finale_winner({"winner": "B"}) == "B"
    assert ls.finale_winner({"stage": "statements"}) is None
    assert ls.finale_winner(None) is None


def test_a_spectator_at_the_finale_gets_the_non_counting_note_and_keeps_the_verdict_on_its_checks():
    t = dict(_t("fin-1", "9:00pm, Day 40", "I watch", phase="finale"), spectator="watch")
    checks = _score_all([t])
    f0 = [c for c in checks if c["id"] == "F0-player-is-spectator"]
    assert len(f0) == 1 and f0[0]["ok"] and f0[0]["severity"] == "note"
    assert "not countable toward the three-clean-runs rule" in f0[0]["detail"]
    assert ls.spectator_finale_turns([t]) == [t]


def test_a_participant_or_a_spectator_before_the_finale_gets_no_note():
    assert not [c for c in _score_all([_t("fin-1", "9:00pm, Day 40", "x", phase="finale")]) if c["id"].startswith("F0")]
    assert not [c for c in _score_all([dict(_t("w1", "9:00pm, Day 10", "x"), spectator="watch")]) if c["id"].startswith("F0")]


# ORW-1765 / ORW-1759: a repeated reply across turns (T2b-repeat-reply) and the juror marker.
REPLY_A = "The finalists take their seats while the jury files in, and the room goes still before the first question."
REPLY_B = "A juror stands and asks the question everyone has been waiting for, and the finalists look at each other."


def _rt(label, text, **kw):
    return dict(_t(label, "9:00pm, Day 40", "I watch", phase="finale"), text=text, reply_hash=ls.reply_hash(text), **kw)


def _t2b(turns):
    return {c["id"]: c for c in _score_all(turns) if c["id"].startswith("T2b-repeat-reply")}


def test_the_same_reply_on_a_later_turn_fails_t2b_and_names_only_the_turns():
    r = _t2b([_rt("fin-1", REPLY_A), _rt("fin-2", REPLY_B), _rt("fin-3", REPLY_A)])
    assert r["T2b-repeat-reply[fin-1]"]["ok"] and r["T2b-repeat-reply[fin-2]"]["ok"]
    bad = r["T2b-repeat-reply[fin-3]"]
    assert not bad["ok"] and bad["severity"] == "fail" and "fin-1" in bad["detail"]
    assert "finalists" not in bad["detail"] and ls.reply_hash(REPLY_A) not in bad["detail"]


def test_markup_and_whitespace_do_not_hide_a_repeated_reply():
    r = _t2b([_rt("fin-1", REPLY_A), _rt("fin-2", "**" + REPLY_A.replace(", ", ",\n") + "**")])
    assert not r["T2b-repeat-reply[fin-2]"]["ok"]


def test_short_replies_and_card_turns_are_never_judged():
    r = _t2b([_rt("fin-1", "Okay."), _rt("fin-2", "Okay."), _rt("fin-3-card", REPLY_A), _rt("fin-4-card", REPLY_A)])
    assert r == {}


def test_a_saved_turn_without_a_recorded_hash_is_hashed_from_its_text():
    a, b = _rt("fin-1", REPLY_A), _rt("fin-2", REPLY_A)
    del a["reply_hash"], b["reply_hash"]
    assert not _t2b([a, b])["T2b-repeat-reply[fin-2]"]["ok"]


def test_the_hash_is_short_and_stable_and_carries_no_text():
    h = ls.reply_hash(REPLY_A)
    assert len(h) == 10 and h == ls.reply_hash("  " + REPLY_A.upper() + " ") and ls.reply_hash("short") is None


def test_a_juror_or_a_pre_jury_evictee_is_marked_out_of_the_finale():
    assert ls.spectator_mode({"player": {"status": "jury"}}) == "jury"
    assert ls.spectator_mode({"player": {"status": "evicted"}}) == "evicted"
    assert ls.spectator_mode({"player": {"status": "evicted", "spectator": "skip"}}) == "skip"
    assert ls.spectator_mode({"player": {"status": "active", "name": "P"}}) is None
    assert ls.spectator_mode({"phase": "finale", "finalists": [{"name": "A"}, {"name": "B"}], "player": {"status": "active", "name": "P"}}) == "not-finalist"
    assert ls.spectator_mode({"phase": "finale", "finalists": [{"name": "P"}, {"name": "B"}], "player": {"status": "active", "name": "P"}}) is None


def test_a_juror_at_the_finale_gets_the_f0_note():
    t = dict(_t("fin-1", "9:00pm, Day 40", "I watch", phase="finale"), spectator="jury")
    f0 = [c for c in _score_all([t]) if c["id"] == "F0-player-is-spectator"]
    assert len(f0) == 1 and f0[0]["ok"] and f0[0]["severity"] == "note" and "not countable" in f0[0]["detail"]


def test_t16_unqualified_count_matching_the_premiere_inside_count_is_not_flagged():  # ORW-1771
    claims = ls.headcount_claims("Thirteen of us are standing in the hall now.")
    assert claims and not claims[0][3]
    n, explicit = claims[0][1], claims[0][3]
    assert ls.headcount_is_inside_count(n, explicit, {"inside": 13, "entrance_stage": "entrances"})
    assert not ls.headcount_is_inside_count(n, explicit, {"inside": 9, "entrance_stage": "entrances"})
    assert not ls.headcount_is_inside_count(n, explicit, {})
    assert not ls.headcount_is_inside_count(16, True, {"inside": 16})   # "all 16 of us" names the house outright and is still checked
    assert not ls.headcount_is_inside_count(n, explicit, {"inside": 13, "entrance_stage": "done"})   # only while the entrances run


def test_t16_wiring_in_score_premiere_entrance():  # ORW-1771
    import inspect
    src = inspect.getsource(ls.score)
    assert "headcount_is_inside_count(n, explicit, t)" in src and src.index("headcount_is_inside_count") < src.index("T16-headcount-includes-the-player")
