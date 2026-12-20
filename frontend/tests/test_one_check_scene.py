"""ORW-1249 S4: the scene circuit-breaker becomes a finding of the one check (narrowed). The breaker's engine-answered verdict is a PURE function (`chat_helpers.scene_break_verdict`); the adapter
`one_check_rules/scene.py` CALLS it; before the check has run the per-chunk breaker only reports (it neither cuts the rest of the round nor emits its cutaway line). The rule is promoted by the go-live setting;
these tests run it in both modes. Stubbed model and engine, invented names."""
import asyncio
import json

import pytest

from test_a2_presence_wall import _house
from test_one_check_wired import BOARD, _clean, _metrics, _on, _rw, _run as _run_with  # noqa: F401
from test_orw408_sentence_rewrite import CLEAN_A, TAIL  # noqa: F401

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off"), pytest.mark.usefixtures("converted_rules_promoted")]

VOTED_OUT = "Before the ceremony starts, Bo Lane tells everyone that Ana Reed has been voted out."
SPEECH = 'Cy Moss leans in. "Bo says Ana Reed has been voted out," he whispers.'
UNNAMED = "Someone has been voted out of the house."
TALLY = "The house votes nine to one."
EARLY = "Bo Lane wins HOH!"


def _sig(**over):
    base = {"week": 1, "phase": "premiere", "pending": None, "hoh": None, "hohName": None, "noms": [], "nomNames": [], "activeNames": ["Ana Reed", "Bo Lane", "Cy Moss"], "vetoHolder": None,
            "vetoHolderName": None, "vetoUsed": False, "playerIsHoh": False, "playerHasVeto": False, "playerStatus": "active", "evicted": 0, "evictedNames": [], "finished": False,
            "room": "kitchen", "present": [], "playerName": "Wren Alder"}
    base.update(over)
    return base


EVICTED = dict(evicted=1, evictedNames=["Ana Reed"], activeNames=["Bo Lane", "Cy Moss"])


def _state(phase="premiere", evict_ana=False, announced=True, house=True):
    st = {"phase": phase, "ceremony": {"hoh": None, "nominees": [], "veto": {}}, "eviction": None, "finished": False, "player": {"id": "p", "name": "Wren Alder", "status": "active"},
          "whereabouts": {"room": "kitchen", "present": [{"name": "Bo Lane"}]}, "timeOfDay": "evening", "beatSeq": 5}
    if house:
        st["house"] = [{"id": "a", "name": "Ana Reed", "status": "evicted" if evict_ana else "active"}, {"id": "b", "name": "Bo Lane", "status": "active"}, {"id": "c", "name": "Cy Moss", "status": "active"}]
    if evict_ana:
        st["eviction"] = {"evictee": {"name": "Ana Reed"}, **({"announced": True} if announced else {})}
    return st


def _verdict(text, live, before=None):
    from routes import chat_helpers as ch
    return ch.scene_break_verdict(text, before, live)


def _check(text, state, before=None, mode="finding", owner="o-s4"):
    from routes import chat_helpers as ch
    from src import one_check
    from src.one_check_rules import scene
    one_check.reset_registry()
    scene.register()
    one_check.RULE_MODES[scene.RULE] = mode
    ch._LAST_BEAT_SIG.pop(ch._desync_key(owner), None)
    if before is not None:
        ch._LAST_BEAT_SIG[ch._desync_key(owner)] = before
    ctx = one_check.CheckContext(owner, "game", reader=lambda o: state)
    try:
        return asyncio.run(one_check.run_check(ctx, text))
    finally:
        ch._LAST_BEAT_SIG.pop(ch._desync_key(owner), None)


# ---- the pure function --------------------------------------------------------------------------------------------------------------------
def test_a_named_vote_result_with_no_eviction_on_the_board_is_one_answered_claim_about_the_evictee():
    v = _verdict(VOTED_OUT, _sig())
    assert len(v) == 1 and v[0].kind == "absent" and v[0].fact_key == "evicted" and v[0].answered and not v[0].in_speech
    assert v[0].sentence == VOTED_OUT and VOTED_OUT[v[0].span[0]:v[0].span[1]] == VOTED_OUT


def test_the_same_sentence_after_the_engine_evicted_her_is_no_claim():
    assert _verdict(VOTED_OUT, _sig(**EVICTED)) == []


@pytest.mark.parametrize("live", [None, {}, {"evicted": 0}, "x"])
def test_an_absent_or_unreadable_board_is_unanswered(live):
    from routes import chat_helpers as ch
    assert _verdict(VOTED_OUT, live) == ch.SCENE_UNANSWERED == "unanswered"


def test_an_absence_verdict_with_no_named_houseguest_is_not_answered():
    v = _verdict(UNNAMED, _sig())
    assert len(v) == 1 and v[0].kind == "absent" and not v[0].answered


def test_a_claim_only_inside_quoted_speech_is_marked_as_speech():
    v = _verdict(SPEECH, _sig())
    assert len(v) == 1 and v[0].in_speech and v[0].answered


def test_narration_with_a_claim_outside_the_quotes_is_not_speech():
    v = _verdict('"No," says Cy Moss. Bo Lane tells everyone that Ana Reed has been voted out.', _sig())
    assert len(v) == 1 and not v[0].in_speech and v[0].sentence.startswith("Bo Lane tells")


def test_a_wrong_tally_and_an_early_claim_are_claims_with_the_baseline():
    t = _verdict(TALLY, _sig(phase="eviction"), before=_sig(phase="eviction"))
    assert len(t) == 1 and t[0].kind == "tally" and t[0].fact_key == "evicted" and t[0].answered
    e = _verdict(EARLY, _sig(phase="hoh"), before=_sig(phase="hoh"))
    assert len(e) == 1 and e[0].kind == "early" and e[0].fact_key == "hoh"
    assert _verdict(TALLY, _sig(phase="eviction")) == [], "no baseline: phantom cannot be told from real (as the breaker)"


def test_the_function_is_pure_no_ledger_no_reground_no_streak_no_stash():
    from routes import chat_helpers as ch
    from src import guard_cuts
    guard_cuts.reset_for_tests()
    snap = (str(guard_cuts.snapshot()), dict(ch._DESYNC_REGROUND), dict(ch._SCENE_REWRITE), dict(ch._CUT_STREAK), dict(ch._EARLY_DROPS))
    for text, live, before in ((VOTED_OUT, _sig(), None), (TALLY, _sig(phase="eviction"), _sig(phase="eviction")), (EARLY, _sig(phase="hoh"), _sig(phase="hoh")), (SPEECH, _sig(), None)):
        _verdict(text, live, before)
    assert snap == (str(guard_cuts.snapshot()), dict(ch._DESYNC_REGROUND), dict(ch._SCENE_REWRITE), dict(ch._CUT_STREAK), dict(ch._EARLY_DROPS))


# ---- the adapter through the frame, both modes --------------------------------------------------------------------------------------------
def test_count_mode_counts_the_finding_and_changes_nothing():
    from src import one_check
    r = _check(VOTED_OUT, _state(), mode="count")
    assert r.result == "pass" and not r.findings and [c.rule for c in r.counted] == ["scene-breaker"]
    assert one_check.stats()["counted"]["scene-breaker"] == 1


def test_finding_mode_gives_one_outcome_finding_with_a_not_yet_correction():
    r = _check(VOTED_OUT, _state(), mode="finding")
    assert r.result == "findings" and len(r.findings) == 1
    f = r.findings[0]
    assert f.rule == "scene-breaker" and f.fact_kind == "outcome" and f.engine_fact == {} and "has not been announced" in f.correction
    assert f.sentence == VOTED_OUT and f.source[-1] == "beatSeq=5"


def test_after_the_engine_evicted_her_there_is_no_finding_in_either_mode():
    for mode in ("count", "finding"):
        r = _check(VOTED_OUT, _state(evict_ana=True), mode=mode)
        assert r.result == "pass" and not r.findings and not r.counted, mode


def test_the_adapter_does_not_read_the_turn_start_board():
    """ORW-1525: "it did not move this turn" is not judged here (with a start board it flagged true standing facts and questions); that is the fact judge's."""
    for text, state, before in ((TALLY, _state(phase="eviction", evict_ana=True), _sig(phase="eviction")),
                                ("Has Ana Reed really been evicted, or is that another rumor?", _state(phase="eviction"), _sig(phase="eviction"))):
        r = _check(text, state, before=before)
        assert not r.findings and not r.counted, text


def test_a_winner_named_while_the_competition_is_still_running_is_a_finding_with_the_roster_claims_on(monkeypatch):
    """ORW-1382 (ships on): the engine has no winner yet, so the narrator naming one is a false result. Turning the roster claims off restores the old silence."""
    r = _check(EARLY, _state(phase="hoh"), before=_sig(phase="hoh"))
    assert [(f.rule, f.fact_kind) for f in r.findings] == [("scene-breaker", "outcome")]
    monkeypatch.setenv("ORWELL_SCENE_ROSTER_CLAIMS", "0")
    r = _check(EARLY, _state(phase="hoh"), before=_sig(phase="hoh"))
    assert not r.findings and not r.counted


def test_an_unreadable_board_is_counted_only_and_the_text_is_unchanged():
    from src import one_check
    for state in (_state(house=False), {"whereabouts": {"room": "kitchen", "present": []}}):
        r = _check(VOTED_OUT, state, mode="finding")
        assert r.result == "pass" and not r.findings and [c.rule for c in r.counted] == ["scene-breaker-unanswered"]
        assert one_check.stats()["counted"] == {"scene-breaker-unanswered": 1}


def test_the_unreadable_state_result_is_the_frames_not_a_cut():
    from src import one_check
    from src.one_check_rules import scene
    one_check.reset_registry()
    scene.register()
    ctx = one_check.CheckContext("o-s4", "game", reader=lambda o: None)
    assert asyncio.run(one_check.run_check(ctx, VOTED_OUT)).result == "state_unreadable"


def test_quoted_speech_and_unnamed_claims_are_count_only_even_in_finding_mode():
    for text in (SPEECH, UNNAMED):
        r = _check(text, _state(), mode="finding")
        assert r.result == "pass" and not r.findings and [c.rule for c in r.counted] == ["scene-breaker-unanswered"], text


def test_the_new_rules_are_registered_in_count_mode_in_the_mode_table():
    from src import one_check
    one_check.reset_registry()
    one_check.register_rule  # noqa: B018
    from src.one_check_rules import register_all
    register_all()
    assert {"scene-breaker", "scene-breaker-unanswered"} <= set(one_check.registered_rules())
    assert one_check.rule_mode("scene-breaker") == one_check.MODE_COUNT == one_check.rule_mode("scene-breaker-unanswered")


# ---- TC-4.3 -------------------------------------------------------------------------------------------------------------------------------
def test_tc43_1_a_hit_whose_engine_answer_is_no_contradiction_changes_nothing():
    """The pattern matches (the gate and the claim patterns see a vote result); the board says it happened: no finding, nothing counted, and the adapter has no way to alter text."""
    from routes import chat_helpers as ch
    assert ch._scene_break_gate(VOTED_OUT)
    r = _check(VOTED_OUT, _state(evict_ana=True), mode="finding")
    assert not r.findings and not r.counted


def test_tc43_2_the_adapter_removes_nothing_and_never_decides_on_a_pattern_alone():
    import inspect
    from src.one_check_rules import scene
    src = inspect.getsource(scene)
    for banned in (".replace(", "re.sub(", "re.compile(", "del ", "text[:", "text[m."):
        assert banned not in src, banned
    assert "scene_break_verdict" in src and "_beat_signature" in src, "the question goes to the breaker's own verifiers and the answer comes from the snapshot"
    from routes import chat_helpers as ch
    fn = inspect.getsource(ch.scene_break_verdict) + inspect.getsource(ch._scene_unit_verdict)
    for banned in ("record_cut", "_reground_enqueue", "_log_scene_cut", "_count_cut", "_SCENE_REWRITE[", "await "):
        assert banned not in fn, banned


# ---- parity -------------------------------------------------------------------------------------------------------------------------------
def _breaker_units(text, live, before, owner="o-par"):
    """The sentences the PER-CHUNK breaker would cut/rewrite with the setting off: each sentence offered to the real `screen_streamed_scene_break` as its own chunk, board stubbed."""
    from routes import chat_helpers as ch
    out = []
    key = ch._desync_key(owner)

    async def cap(user):
        return live

    async def go():
        for m in ch._SENTENCE_UNIT_RE.finditer(text):
            u = m.group(0)
            if not u.strip():
                continue
            ch._LAST_BEAT_SIG.pop(key, None)
            if before:
                ch._LAST_BEAT_SIG[key] = before
            ch._SCENE_REWRITE.pop(key, None)
            cut = await ch.screen_streamed_scene_break(owner, u)
            rewrote = ch.take_scene_rewrite(owner) is not None
            if cut or rewrote:
                out.append(u.strip())
    real = ch._capture_beat_signature
    ch._capture_beat_signature = cap
    try:
        asyncio.run(go())
    finally:
        ch._capture_beat_signature = real
        ch._LAST_BEAT_SIG.pop(key, None)
        ch._DESYNC_REGROUND.pop(key, None)
        ch._CUT_STREAK.pop(key, None)
        ch._EARLY_DROPS.pop(key, None)
    return out


# (name, text, live, before, the narrowed sentences: reported but count-only)
SHAPES = [
    ("named_absence", VOTED_OUT, _sig(), None, []),
    ("named_absence_after_eviction", VOTED_OUT, _sig(**EVICTED), None, []),
    ("unnamed_absence", UNNAMED, _sig(), None, [UNNAMED]),
    ("speech_claim", SPEECH, _sig(), None, [SPEECH.split("leans in. ")[1]]),
    ("tally", TALLY, _sig(phase="eviction"), _sig(phase="eviction"), []),
    ("early_claim", EARLY, _sig(phase="hoh"), _sig(phase="hoh"), []),
    ("mixed", "The kettle clicks. " + VOTED_OUT + " " + UNNAMED + " Rain taps the glass.", _sig(), None, [UNNAMED]),
]


@pytest.mark.parametrize("name,text,live,before,narrowed", SHAPES, ids=[s[0] for s in SHAPES])
def test_parity_the_sentences_the_breaker_would_cut_are_the_ones_the_adapter_reports_minus_the_listed_narrowings(name, text, live, before, narrowed):
    cut = _breaker_units(text, live, before)
    v = _verdict(text, live, before)
    reported = [c.sentence for c in v]
    assert reported == cut, name
    findings = [c.sentence for c in v if c.answered and not c.in_speech]
    assert [s for s in reported if s not in findings] == narrowed, name
    assert sorted(findings + narrowed) == sorted(cut), "every sentence the breaker cuts is a finding or a listed narrowing"


def test_parity_over_the_chunk_invariance_corpus_nothing_is_cut_and_nothing_is_reported():
    from _chunk_invariance_corpus import CORPUS
    for key, text, casting in CORPUS:
        if casting:
            continue
        assert _breaker_units(text, _sig(), _sig()) == [] == _verdict(text, _sig(), _sig()), key


# ---- the loop: before the check the breaker reports, after it the rewrite meets it as today -------------------------------------------------
LOOP_BOARD = dict(BOARD, phase="premiere", house=_house(active=["Ana Reed", "Bo Lane"]), ceremony={"hoh": None, "nominees": [], "veto": {}}, eviction=None, finished=False,
                  player={"id": "p", "name": "Wren Alder", "status": "active"})
SCENE_DRAFT = [CLEAN_A, VOTED_OUT + " ", TAIL]
SCENE_ROUNDS = [{"deltas": SCENE_DRAFT, "calls": [{"name": "advanceGame", "arguments": "{}"}]}, {"deltas": ["The morning moves on."]}]
REWRITE = "Ana Reed tops up the kettle. She hums to herself."


@pytest.fixture
def only_the_breaker(monkeypatch):
    """The role-claim screen and the outcome guard / chyron rail are other rules' slices and also drop a named vote-result sentence per chunk: they are stood down here so the breaker is what meets the draft."""
    from routes import chat_helpers as ch

    async def keep(user, text, *a, **k):
        return text, ()
    monkeypatch.setattr(ch, "screen_role_claims_ex", keep)
    from src import agent_loop as al

    async def same(text, owner, *a, **k):
        return text
    monkeypatch.setattr(al, "_pre_emission_outcome_guard", same)  # the outcome guard and the chyron rail (S5) drop the same sentence per chunk

    async def grounded(user, draft, tools, **k):
        return ch.GroundedDraftResult(draft, "pass", None)
    monkeypatch.setattr(ch, "enforce_grounded_draft", grounded)  # the round-end overclaim excision (S9) replaces the same sentence


def _stub_breaker(monkeypatch, directive="cut"):
    from routes import chat_helpers as ch
    calls = []

    async def spy(user, text):
        calls.append(text)
        return directive if "voted out" in text else None  # cuts the chunk that carries the claim, as the real breaker would
    monkeypatch.setattr(ch, "screen_streamed_scene_break", spy)
    return calls


def _real_board(monkeypatch, live):
    from routes import chat_helpers as ch

    async def cap(user):
        return live
    monkeypatch.setattr(ch, "_capture_beat_signature", cap)


def _drive(monkeypatch, rounds, owner, **kw):
    return _run_with(monkeypatch, rounds, state=LOOP_BOARD, owner=owner, **kw)


def _cutaway():
    from src import agent_loop as al
    return al._SCENE_CUTAWAY_LINE


def test_setting_off_the_breaker_runs_per_chunk_and_the_cutaway_line_appears(monkeypatch, only_the_breaker):
    calls = _stub_breaker(monkeypatch)
    _on(monkeypatch, False)
    shown, _, _ = _drive(monkeypatch, SCENE_ROUNDS, "s4-off")
    assert any("voted out" in c for c in calls), "the per-chunk breaker was asked"
    assert CLEAN_A.strip() in shown and "voted out" not in shown and TAIL.strip() not in shown, "the claim and the whole rest of the round were cut"


def test_setting_on_with_the_rule_not_promoted_the_per_chunk_breaker_still_cuts(monkeypatch, only_the_breaker):
    calls = _stub_breaker(monkeypatch)
    _on(monkeypatch)
    _real_board(monkeypatch, _sig())
    _rw(monkeypatch, REWRITE)
    shown, _, _ = _drive(monkeypatch, SCENE_ROUNDS, "s4-unpromoted")
    assert any("voted out" in c for c in calls) and "voted out" not in shown, "count mode keeps the screen that acts today"


def test_setting_on_in_finding_mode_no_cutaway_line_appears(monkeypatch, only_the_breaker):
    from src import one_check
    mode = "finding"
    _on(monkeypatch)
    calls = _stub_breaker(monkeypatch)
    _real_board(monkeypatch, _sig())
    _rw(monkeypatch, REWRITE)
    real_register = one_check.register_rule

    def reg(name, kind, fn, mode=None, _want=mode):
        real_register(name, kind, fn, mode=_want if name == "scene-breaker" else mode)
    monkeypatch.setattr(one_check, "register_rule", reg)
    shown, stored, extra = _drive(monkeypatch, SCENE_ROUNDS, f"s4-on-{mode}")
    assert _cutaway()[:40] not in shown and not any(_cutaway()[:40] in c for c in extra["chunks"])
    assert calls == [], "the per-chunk breaker is stood down for the draft and for the rewrite"
    assert shown.strip() == REWRITE


def test_setting_on_in_finding_mode_the_rewrite_note_names_the_not_yet_fact_and_the_ledger_has_the_finding(monkeypatch, only_the_breaker):
    from src import guard_cuts, one_check
    _on(monkeypatch)
    _real_board(monkeypatch, _sig())
    calls = _rw(monkeypatch, REWRITE)
    real_register = one_check.register_rule
    monkeypatch.setattr(one_check, "register_rule", lambda n, k, f, mode=None: real_register(n, k, f, mode=one_check.MODE_FINDING if n == "scene-breaker" else mode))
    _drive(monkeypatch, SCENE_ROUNDS, "s4-find")
    assert len(calls) == 1 and "has not been announced" in calls[0][-1]["content"] and "Ana Reed has been voted out" in calls[0][-1]["content"]
    seen = str(guard_cuts.snapshot())
    assert "check-rewrite:scene-breaker" in seen
    for gone in ("scene-breaker-remainder", "'scene-breaker'", "cutaway-line"):
        assert gone not in seen.replace("check-rewrite:scene-breaker", ""), gone


def test_setting_on_in_count_mode_the_finding_is_counted_so_the_ledger_is_complete(monkeypatch, only_the_breaker):
    from src import one_check
    _on(monkeypatch)
    _stub_breaker(monkeypatch, directive=None)
    _real_board(monkeypatch, _sig())
    _rw(monkeypatch, REWRITE)
    _drive(monkeypatch, SCENE_ROUNDS, "s4-count")
    assert one_check.stats()["counted"].get("scene-breaker", 0) == 1


def test_the_correction_for_an_unannounced_result_is_content_free(monkeypatch):
    """The frame builds it: "not announced", never the claim's names, a hidden value or a sentence number (ORW-1383: the note quotes the sentence itself)."""
    r = _check(VOTED_OUT + " Bo Lane smiles.", dict(_state(), eviction={"evictee": {"name": "Hidden Zed"}}), mode="finding")
    c = r.findings[0].correction
    assert c == "this sentence states who was evicted, which has not been announced; leave it out."  # ORW-1737: it names WHICH result, never a name
    assert "Hidden" not in c and "Ana" not in c and "Bo" not in c


# ---- the setting off: byte-identical, including the breaker's own shapes -----------------------------------------------------------------------
def _off_cases():
    return [("named_absence", SCENE_ROUNDS), ("named_absence_no_tool", [{"deltas": SCENE_DRAFT}]), ("speech_claim", [{"deltas": [CLEAN_A, SPEECH + " ", TAIL]}]), ("unnamed_absence", [{"deltas": [CLEAN_A, UNNAMED + " ", TAIL]}]),
            ("two_rounds", [{"deltas": ["Ana Reed nods. ", VOTED_OUT + " "], "calls": [{"name": "advanceGame", "arguments": "{}"}]}, {"deltas": ["Everything's on file."]}])]


def _off_drive(monkeypatch, rounds, setting, owner):
    from src import guard_cuts
    guard_cuts.reset_for_tests()
    if setting is not None:
        _on(monkeypatch, setting)
    shown, stored, extra = _drive(monkeypatch, [dict(r) for r in rounds], owner, redo=REWRITE)
    return shown, stored, _metrics(extra["chunks"]).get("round_texts"), json.dumps(guard_cuts.snapshot(), sort_keys=True, default=str)


def test_off_path_the_breakers_own_shapes_are_identical_absent_off_and_unwired(monkeypatch, only_the_breaker):
    import os
    from src import agent_loop as al
    _real_board(monkeypatch, _sig())
    real_active = al.one_check_active
    dump = {}
    for name, rounds in _off_cases():
        a = _off_drive(monkeypatch, rounds, None, "s4-off-a")
        b = _off_drive(monkeypatch, rounds, False, "s4-off-b")
        monkeypatch.setattr(al, "one_check_active", lambda gm: False)
        c = _off_drive(monkeypatch, rounds, None, "s4-off-c")
        monkeypatch.setattr(al, "one_check_active", real_active)
        dump[name] = a
        assert a == b == c, name
        assert "check-rewrite" not in a[3], name
    assert any("scene-breaker" in v[3] for v in dump.values()), "the fixture reaches the breaker: it cut and left its ledger line"
    assert "voted out" not in dump["named_absence"][0] and "scene-breaker-remainder" in dump["named_absence"][3], "the setting off: the breaker cut the claim and the rest of the round, as on the base"
    if os.environ.get("ORWELL_OC_DUMP"):  # run on the base commit and here, then diff the two files
        with open(os.environ["ORWELL_OC_DUMP"], "w") as fh:
            json.dump(dump, fh, sort_keys=True, indent=1)


def test_with_the_setting_off_the_check_is_never_called_for_the_breakers_shapes(monkeypatch, only_the_breaker):
    from src import one_check, one_check_turn
    seen = []

    async def spy(*a, **k):
        seen.append(1)
        raise AssertionError("run_check called with the setting off")
    monkeypatch.setattr(one_check, "run_check", spy)
    monkeypatch.setattr(one_check_turn, "check_turn", spy)
    _real_board(monkeypatch, _sig())
    _on(monkeypatch, False)
    for _name, rounds in _off_cases():
        _drive(monkeypatch, [dict(r) for r in rounds], "s4-spy", redo=REWRITE)
    assert seen == []
