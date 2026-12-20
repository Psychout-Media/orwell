"""ORW-1249 S2: the one check wired into the game turn (setting `game_one_check`, hold on). Stubbed model and engine, invented names. The rewrite call is stubbed at its helper."""
import asyncio
import json

import pytest

from test_a2_presence_wall import _house, _state
from test_orw408_sentence_rewrite import CLEAN_A, TAIL, _drive, _rewrite_on  # noqa: F401
from test_orw1235_whole_reply import _PHANTOM, _REDO, _frames, _prose_frames, _route_text

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off"), pytest.mark.usefixtures("converted_rules_promoted")]

BOARD = dict(_state("living-room", present=["Ana Reed"], house=_house(active=["Ana Reed", "Bo Lane"])), asleep=[{"name": "Sleeper Role"}], beatSeq=3)
PLAIN = "Ana Reed is the only one here with you right now."
CALLS = [{"name": "advanceGame", "arguments": "{}"}]


@pytest.fixture(autouse=True)
def _reading_call_off(monkeypatch):
    """ORW-1300: these tests script the narrator's own turn with a stub model, which is the reading-call-off (rollback) path."""
    monkeypatch.setenv("ORWELL_READING_CALL", "0")


@pytest.fixture(autouse=True)
def _clean():
    from src import guard_cuts, one_check
    one_check.reset_registry()
    guard_cuts.reset_for_tests()
    yield
    one_check.reset_registry()
    guard_cuts.reset_for_tests()


def _on(monkeypatch, on=True):
    from src import settings as st
    real = st.get_setting
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: on if k == "game_one_check" else real(k, d))


def _rw(monkeypatch, reply="", exc=None, delay=0.0):
    from src import agent_loop as al
    calls = []

    async def stub(msgs, endpoint_url, model, headers, max_tokens, owner, **_kw):  # ORW-1383: the call class is a keyword
        calls.append(msgs)
        if delay:
            await asyncio.sleep(delay)
        if exc:
            raise exc
        return reply
    monkeypatch.setattr(al, "_one_check_rewrite_text", stub)
    return calls


def _run(monkeypatch, rounds, state=BOARD, owner="oc2", extra=None, redo=""):
    from src import orwell_engine as oe

    async def board(user=None, timeout=None):
        return dict(state) if state else {}
    monkeypatch.setattr(oe, "get_game_state", board)
    extra = {} if extra is None else extra
    shown, _c, stored, _n = _drive(monkeypatch, rounds_scripts=rounds, state=state, owner=owner, extra=extra, redo=redo)
    return _route_text(extra["chunks"]), stored, extra


def _metrics(chunks):
    return next((d["data"] for _, d in _frames(chunks) if d.get("type") == "metrics"), {})


def _delta_frames(chunks):
    return [d for d in _prose_frames(chunks)]


# ---- TC-4.2 ----------------------------------------------------------------------------------------------------------------------------
def test_a_draft_that_puts_an_absent_houseguest_in_the_room_is_replaced_whole_by_a_clean_rewrite(monkeypatch):
    _on(monkeypatch)
    calls = _rw(monkeypatch, _REDO)
    shown, stored, extra = _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}])
    assert shown.strip() == _REDO and len(calls) == 1
    assert len(_delta_frames(extra["chunks"])) == 1, "exactly one text event: the rewrite; nothing before the check"
    assert not any("never gone" in c or CLEAN_A.strip() in c for c in extra["chunks"])


def test_both_drafts_wrong_gives_only_the_plain_line_with_no_fragment_of_either(monkeypatch):
    _on(monkeypatch)
    _rw(monkeypatch, 'Bo Lane says, "Still here." ' + _REDO)
    shown, _, extra = _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}])
    assert shown.strip() == PLAIN
    assert not any(x in shown for x in ("kitchen", "kettle", "Still here", "hums"))


def test_the_rewrite_request_names_the_fact_and_nothing_is_carried_to_the_next_turn(monkeypatch):
    from routes import chat_helpers as ch
    _on(monkeypatch)
    calls = _rw(monkeypatch, _REDO)
    _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}], owner="oc2-carry")
    note = calls[0][-1]["content"]
    assert calls[0][-1]["role"] == "user" and "Production note" in note and "Bo Lane is not here" in note and "Ana Reed" in note
    assert calls[0][-2] == {"role": "assistant", "content": (CLEAN_A + _PHANTOM + TAIL).strip()}
    assert not any(m.get("tool_calls") for m in calls[0])
    assert ch._reground_segments(ch._desync_key("oc2-carry")) == [], "the wall queued no re-ground, so nothing of the note or the draft reaches the next prompt"


def test_the_rewrite_call_is_at_narration_temperature_non_streaming_without_tools(monkeypatch):
    import src.llm_core as lc
    from src import agent_loop as al
    seen = {}

    async def fake(*a, **k):
        seen.update(k)
        return "<think>x</think>Ana Reed waits."
    monkeypatch.setattr(lc, "llm_call_async", fake)
    out = asyncio.run(al._one_check_rewrite_text([{"role": "user", "content": "x"}], "u", "m", {}, 4096, "o"))
    assert out == "Ana Reed waits." and seen["temperature"] == 0.7 and seen["timeout"] == 12  # ORW-1327 (TC-7.2): the same temperature as the first draft
    assert seen["max_retries"] == 1 and "tools" not in seen  # ORW-1531: one attempt (0 used to be no attempt at all)
    assert seen["call_class"] == "narration"  # ORW-1383 (AA): the draft's own class: its token policy, and its spend metered and traced under it


def test_a_clean_draft_is_released_as_is_with_one_journal_line(monkeypatch, caplog):
    import logging
    caplog.set_level(logging.INFO)
    _on(monkeypatch)
    calls = _rw(monkeypatch, "never used")
    shown, _, extra = _run(monkeypatch, [{"deltas": [CLEAN_A, TAIL]}])
    assert shown.strip() == (CLEAN_A + TAIL).strip() and calls == []
    line = [r.getMessage() for r in caplog.records if r.getMessage().startswith("[one-check]")]
    assert len(line) == 1 and "findings=0" in line[0] and "result=pass" in line[0] and "rewrite=0" in line[0]


def test_the_journal_and_ledger_for_a_rewritten_turn_carry_names_and_numbers_only(monkeypatch, caplog):
    import logging
    from src import guard_cuts
    caplog.set_level(logging.INFO)
    _on(monkeypatch)
    _rw(monkeypatch, _REDO)
    _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}])
    line = [r.getMessage() for r in caplog.records if r.getMessage().startswith("[one-check]")]
    assert len(line) == 1 and "result=rewritten" in line[0] and "rules=presence-wall" in line[0] and "rewrite=1" in line[0] and "check_ms=" in line[0] and "rewrite_ms=" in line[0]
    assert "never gone" not in line[0] and "Bo Lane" not in line[0]
    snap = guard_cuts.snapshot()
    assert "check-rewrite:presence-wall" in str(snap)
    for gone in ("presence-wall", "predisplay-withhold", "predisplay-drop"):
        assert gone not in {k for k in (snap.get("counts") or snap) if isinstance(k, str)}, "the per-chunk cuts are off: only the check-rewrite line records the finding"


# ---- failures of the rewrite -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["tool", "empty", "error"])
def test_a_rewrite_that_calls_a_tool_is_empty_or_fails_gives_the_plain_line(monkeypatch, how):
    _on(monkeypatch)
    if how == "error":
        _rw(monkeypatch, exc=RuntimeError("boom"))
    else:
        _rw(monkeypatch, '<invoke name="advanceGame"></invoke>' if how == "tool" else "  ")
    shown, _, _ = _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}])
    assert shown.strip() == PLAIN


def test_a_rewrite_that_times_out_gives_the_plain_line(monkeypatch):
    from src import one_check_turn
    _on(monkeypatch)
    monkeypatch.setattr(one_check_turn, "REWRITE_TIMEOUT_S", 0.05)
    _rw(monkeypatch, _REDO, delay=5)
    shown, _, _ = _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}])
    assert shown.strip() == PLAIN


def test_a_stop_during_the_rewrite_delivers_and_saves_nothing(monkeypatch):
    from src import agent_loop as al
    _on(monkeypatch)
    _rw(monkeypatch, exc=asyncio.CancelledError())
    out = []
    real = al._HeldReply.feed

    async def spy(self, evt):
        r = await real(self, evt)
        out.extend(r)
        return r
    monkeypatch.setattr(al._HeldReply, "feed", spy)
    with pytest.raises(BaseException):
        _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}])
    assert not [c for c in out if c.startswith("data: {") and '"delta"' in c], "no text of the draft or a partial reaches the client"


# ---- O3: the state cannot be read ------------------------------------------------------------------------------------------------------
def test_an_unreadable_state_gives_the_pause_line_and_stores_no_narrator_reply(monkeypatch):
    from src import agent_loop as al
    from src import orwell_engine as oe
    _on(monkeypatch)
    calls = _rw(monkeypatch, _REDO)
    noted = []
    monkeypatch.setattr(al, "_note_counter", lambda owner, name, n=1: noted.append(name))

    async def down(*a, **k):
        raise RuntimeError("engine down")
    monkeypatch.setattr(oe, "get_game_state_polled", down)
    shown, stored, extra = _run(monkeypatch, [{"deltas": [CLEAN_A, TAIL]}], state=None)
    assert shown.strip() == al._NARRATOR_AWAY_LINE and calls == []
    assert any('"narrator_paused"' in c for c in extra["chunks"]), "the route sees a paused turn: nothing is folded or recorded"
    assert not any(CLEAN_A.strip() in c for c in extra["chunks"])
    assert [t for t in _metrics(extra["chunks"]).get("round_texts", []) if t] == []
    assert "one-check-pause" in noted


# ---- findings cap, no hidden state, publicity -----------------------------------------------------------------------------------------
def test_more_than_twelve_findings_put_twelve_in_the_note_and_count_the_rest():
    from src import one_check as oc
    from src import one_check_turn as oct
    oc.reset_registry()
    sents = [f"Sentence number {i} is here." for i in range(20)]
    text = " ".join(sents)

    def many(t, snap, ctx):
        pos = 0
        for i, s in enumerate(sents, 1):
            a = t.index(s, pos)
            pos = a + len(s)
            yield oc.Hit(i, (a, a + len(s)), s)
    oc.register_rule("fake-many", "knowledge", many, mode=oc.MODE_FINDING)
    sent = []

    async def rewrite(msgs):
        sent.append(msgs)
        return "Fine."
    v = asyncio.run(oct.check_turn("o", text, messages=[{"role": "user", "content": "x"}], rewrite=rewrite, reader=lambda o: {"whereabouts": {"present": [{"name": "Ana Reed"}]}}))
    note = sent[0][-1]["content"]
    assert v.findings == 20 and v.capped == 8 and "(12)" in note and "(13)" not in note and v.result == "rewritten"


def test_the_rewrite_prompt_carries_no_hidden_state_from_a_fixture_full_of_hidden_fields():
    from test_one_check_frame import HIDDEN, STATE
    from src import one_check_turn as oct
    sent = []

    async def rewrite(msgs):
        sent.append(msgs)
        return "Wren Alder waits by the door."
    v = asyncio.run(oct.check_turn("o", 'Juno Pike says, "Morning, everyone." ', messages=[{"role": "system", "content": "narrator"}, {"role": "user", "content": "I wait."}], rewrite=rewrite, reader=lambda o: STATE))
    assert v.result == "rewritten" and v.rules == ("predisplay-asleep",)
    blob = json.dumps(sent[0])
    assert not any(h in blob for h in HIDDEN) and "Juno Pike is asleep here" in blob


def test_the_frame_tests_are_not_disturbed_by_the_wiring():
    from src import one_check as oc
    assert oc.MAX_REWRITE_FINDINGS == 6 and oc.READ_TIMEOUT_S == 1.0


# ---- TC-4.1 crit 1: every class this slice owns --------------------------------------------------------------------------------------
def _ceremony(decision):
    h = {"id": "h", "name": "Alpha Holder"}
    return {"hoh": {"id": "b", "name": "Bravo Boss"}, "nominees": [{"id": "n1", "name": "Charlie Nominee"}, {"id": "n2", "name": "Delta Nominee"}],
            "veto": {"holder": h, "used": False, "players": [], "decision": decision}}


def _deal():
    return {"id": "d1", "parties": [{"id": "player", "name": "Player Role"}, {"id": "a", "name": "Ana Reed"}], "kind": "safety", "terms": "keep safe", "status": "open"}


HOUSE3 = [{"id": "a", "name": "Ana Reed", "status": "active"}, {"id": "b", "name": "Bo Lane", "status": "active"}]
CLASSES = [
    ("presence", 'Bo Lane says, "I was never gone." ', BOARD, "presence-wall"),
    ("asleep", "Sleeper Role walks into the kitchen. ", BOARD, "predisplay-asleep"),
    ("clock", "It's 8:15 in the morning. ", BOARD, "predisplay-clock"),
    ("bed", "You were told the double is yours. ", {"timeOfDay": "night", "whereabouts": {"room": "bedroom-c", "present": [], "bedLayout": {"singles": 5, "doubles": 0}}}, "predisplay-bed"),
    ("schedule", "The nominations happen tonight. ", {"daySchedule": {"next": "nominations", "tomorrow": True}}, "predisplay-schedule"),
    ("veto", "\"I'm not using it,\" Alpha Holder says flatly. ", {"ceremony": _ceremony({"made": False})}, "predisplay-outcome"),
    ("evictee", "Delta Nominee, you have been evicted from the Big Brother house. ", {"eviction": {"evictee": {"id": "n1", "name": "Charlie Nominee"}}, "ceremony": _ceremony({"made": True, "used": False})}, "predisplay-outcome"),
    ("deal", "You think about your deal with Bo Lane. ", {"house": HOUSE3, "deals": [_deal()]}, "predisplay-knowledge"),
    ("meeting", "Bo Lane admits it, quietly. ", {"house": HOUSE3, "houseMeetingHeard": {"caller": "Ana Reed", "accused": "Bo Lane", "claim": {"kind": "lied", "subject": "Bo Lane"}, "answer": "deny"}}, "predisplay-knowledge"),
]


@pytest.mark.parametrize("label,text,state,rule", CLASSES, ids=[c[0] for c in CLASSES])
def test_each_class_this_slice_owns_is_a_finding_with_a_whitelisted_correction(monkeypatch, label, text, state, rule):
    import src.zero_clocks as zc
    monkeypatch.setattr(zc, "zero_clocks_on", lambda: True)
    from src import one_check as oc
    from src.one_check_rules import register_all
    oc.reset_registry()
    register_all()
    ctx = oc.CheckContext("o", "game", reader=lambda o: state)
    res = asyncio.run(oc.run_check(ctx, "The hall is quiet. " + text))
    got = [f for f in res.findings if f.rule == rule]
    assert got and got[0].sentence_no == 2 and text.strip().startswith(got[0].sentence), (label, [f.rule for f in res.findings])
    clean = asyncio.run(oc.run_check(ctx, "The hall is quiet. "))
    assert clean.result == oc.RESULT_PASS


# ---- reviews Y and J -------------------------------------------------------------------------------------------------------------------
def test_review_y_a_conflicting_last_sentence_is_a_finding_not_a_dropped_sentence(monkeypatch):
    _on(monkeypatch)
    _rw(monkeypatch, "The hall is quiet. Ana Reed stays where she is.")
    text = "The hall is quiet. Sleeper Role walks into the kitchen."
    shown, _, _ = _run(monkeypatch, [{"deltas": [text]}])
    assert shown.strip() == "The hall is quiet. Ana Reed stays where she is."
    _rw(monkeypatch, "")
    shown, _, _ = _run(monkeypatch, [{"deltas": [text]}])
    assert shown.strip() == PLAIN, "never the draft with the sentence cut out"


def test_review_j_a_split_quote_speaker_is_caught_and_a_three_sentence_quote_about_the_absent_is_not(monkeypatch):
    _on(monkeypatch)
    calls = _rw(monkeypatch, _REDO)
    split = 'Ana Reed pours the tea. "I was never gone. I was right here," Bo Lane says, "the whole night." '
    shown, _, _ = _run(monkeypatch, [{"deltas": [split, TAIL]}])
    assert shown.strip() == _REDO and len(calls) == 1
    talk = 'Ana Reed leans on the counter. "I saw Bo Lane this morning. Bo Lane sits upstairs most nights. He hates the kitchen," she says. '
    shown, _, _ = _run(monkeypatch, [{"deltas": [talk, TAIL]}])
    assert len(calls) == 1 and "Bo Lane sits upstairs most nights." in shown


def test_review_j_a_clean_two_round_turn_keeps_its_round_break_and_a_rewritten_one_joins_to_what_is_shown(monkeypatch):
    from routes import chat_helpers as ch
    _on(monkeypatch)
    calls = _rw(monkeypatch, "Ana Reed nods. I'll make this official.\n\nEverything's on file.")
    shown, _, extra = _run(monkeypatch, [{"deltas": ["Ana Reed nods. ", "I'll make this official."], "calls": CALLS}, {"deltas": ["Everything's on file."]}])
    assert "official.\n\nEverything's on file." in shown and calls == []
    assert ch._round_join_exact(_metrics(extra["chunks"])["round_texts"]) == shown.strip()
    shown, _, extra = _run(monkeypatch, [{"deltas": ["Ana Reed nods. ", "I'll make this official."], "calls": CALLS}, {"deltas": [_PHANTOM]}])
    assert len(calls) == 1 and shown.strip() == "Ana Reed nods. I'll make this official.\n\nEverything's on file."
    m = _metrics(extra["chunks"])
    assert ch._round_join_exact(m["round_texts"]) == shown.strip() and m["tool_events"], "reload equals live on a rewritten turn with tool events"
    md = {"round_texts": list(m["round_texts"]), "tool_events": m["tool_events"]}
    ch._reconcile_round_texts(md, shown.strip(), "oc2")
    assert md["round_texts"] == m["round_texts"] and "round-text-mismatch" not in str(__import__("src.guard_cuts", fromlist=["x"]).snapshot())


# ---- the per-chunk rules stand down only under the setting -----------------------------------------------------------------------------------
def test_with_the_setting_on_the_per_chunk_cuts_do_not_alter_the_text_before_the_check(monkeypatch):
    from src import guard_cuts
    _on(monkeypatch)
    _rw(monkeypatch, _REDO)
    _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}])
    seen = str(guard_cuts.snapshot())
    for gone in ("presence-wall", "predisplay-withhold", "predisplay-drop"):
        assert gone not in seen.replace("check-rewrite:presence-wall", ""), gone


# ---- off path: the setting off is the base path ------------------------------------------------------------------------------------------
def _ledger_lines():
    from src import guard_cuts
    return json.dumps(guard_cuts.snapshot(), sort_keys=True, default=str)


def _off_scenarios():
    return [
        ("clean", [{"deltas": [CLEAN_A, TAIL]}]),
        ("phantom_redo", [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}]),
        ("narrated_phantom", [{"deltas": ["Bo Lane steps in and sits by the window. ", TAIL]}]),
        ("asleep", [{"deltas": ["The hall is quiet. Sleeper Role walks into the kitchen."]}]),
        ("two_rounds", [{"deltas": ["Ana Reed nods. ", "I'll make this official."], "calls": CALLS}, {"deltas": ["Everything's on file."]}]),
        ("tool_round_phantom", [{"deltas": [CLEAN_A, _PHANTOM, TAIL], "calls": CALLS}, {"deltas": ["The morning moves on."]}]),
    ]


def _chunk_corpus():
    from _chunk_invariance_corpus import CORPUS
    return [(k, t) for k, t, casting in CORPUS if not casting][:12]


def _drive_off(monkeypatch, rounds, setting):
    from src import guard_cuts
    guard_cuts.reset_for_tests()
    if setting is not None:
        _on(monkeypatch, setting)
    shown, stored, extra = _run(monkeypatch, rounds, redo=_REDO)
    return shown, stored, _metrics(extra["chunks"]).get("round_texts"), _ledger_lines()


def test_off_path_the_setting_off_gives_identical_shown_stored_round_texts_and_ledger_lines(monkeypatch):
    """Absent, explicitly off, and with the wired code made unreachable give the same shown, stored and round texts and the same ledger lines for the played shapes and the chunk-invariance corpus."""
    import os
    from src import agent_loop as al
    real_active = al.one_check_active
    cases = _off_scenarios() + [(k, [{"deltas": [t]}]) for k, t in _chunk_corpus()]
    expect = {"phantom_redo": _REDO, "narrated_phantom": _REDO}
    dump = {}
    for name, rounds in cases:
        a = _drive_off(monkeypatch, [dict(r) for r in rounds], None)
        b = _drive_off(monkeypatch, [dict(r) for r in rounds], False)
        monkeypatch.setattr(al, "one_check_active", lambda gm: False)
        c = _drive_off(monkeypatch, [dict(r) for r in rounds], None)
        monkeypatch.setattr(al, "one_check_active", real_active)
        dump[name] = a
        assert a == b == c, name
        assert "check-rewrite" not in a[3] and "check-plain-line" not in a[3], name
        if name in expect:
            assert a[0].strip() == expect[name], name
    if os.environ.get("ORWELL_OC_DUMP"):  # one-off: the same test run on the base commit writes its own dump; the two files are diffed by hand
        with open(os.environ["ORWELL_OC_DUMP"], "w") as fh:
            json.dump(dump, fh, sort_keys=True, indent=1)


def test_a_rejected_rewrite_logs_why_by_rule_name_only(monkeypatch, caplog):  # ORW-1737
    import logging
    _on(monkeypatch)
    _rw(monkeypatch, 'Bo Lane says, "Still here." ' + _REDO)  # the rewrite still carries the phantom: the re-check finds it again
    with caplog.at_level(logging.INFO):
        _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}])
    msgs = [r.getMessage() for r in caplog.records if "[one-check-diag] rewrite not taken" in r.getMessage()]
    assert len(msgs) == 1 and msgs[0].startswith("[one-check-diag] rewrite not taken: why=recheck-findings:") and "Bo Lane" not in msgs[0] and "Still here" not in msgs[0]


def test_an_empty_rewrite_is_logged_as_empty_and_a_taken_one_logs_nothing(monkeypatch, caplog):  # ORW-1737
    import logging
    _on(monkeypatch)
    _rw(monkeypatch, "")
    with caplog.at_level(logging.INFO):
        _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}])
    assert any("rewrite not taken: why=empty" in r.getMessage() for r in caplog.records)
    caplog.clear()
    _rw(monkeypatch, "Ana Reed looks around the room, just the two of you.")
    with caplog.at_level(logging.INFO):
        _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}], owner="oc-diag-ok")
    assert not any("rewrite not taken" in r.getMessage() for r in caplog.records)


# ---- ORW-1737: a second rewrite before the plain line (TC-4.2 amended 2026-12-20) ----------------------------------------------------
def _rw_seq(monkeypatch, replies):
    from src import agent_loop as al
    calls = []

    async def stub(msgs, endpoint_url, model, headers, max_tokens, owner, **_kw):
        calls.append(msgs)
        return replies[min(len(calls) - 1, len(replies) - 1)]
    monkeypatch.setattr(al, "_one_check_rewrite_text", stub)
    return calls


BAD_REWRITE = 'Bo Lane says, "Still here." ' + _REDO


def test_a_rewrite_the_check_rejects_gets_one_more_rewrite_before_the_plain_line(monkeypatch):
    _on(monkeypatch)
    calls = _rw_seq(monkeypatch, [BAD_REWRITE, _REDO])
    shown, _, _ = _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}])
    assert shown.strip() == _REDO and len(calls) == 2
    note2 = calls[1][-1]["content"]
    assert calls[1][-2] == {"role": "assistant", "content": BAD_REWRITE} and "Production note" in note2 and "Bo Lane is not here" in note2  # it corrects the FIRST rewrite, by the re-check's own finding


def test_two_rejected_rewrites_give_the_plain_line_and_no_third_call(monkeypatch):
    _on(monkeypatch)
    calls = _rw_seq(monkeypatch, [BAD_REWRITE])
    shown, _, _ = _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}])
    assert shown.strip() == PLAIN and len(calls) == 2
    assert not any(x in shown for x in ("Still here", "never gone"))


def test_no_second_rewrite_when_the_turn_is_out_of_its_time_budget(monkeypatch):
    from src import one_check_turn as oct
    _on(monkeypatch)
    monkeypatch.setattr(oct, "SECOND_REWRITE_BUDGET_S", 0.0)
    calls = _rw_seq(monkeypatch, [BAD_REWRITE, _REDO])
    shown, _, _ = _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}])
    assert shown.strip() == PLAIN and len(calls) == 1


def test_a_clean_first_rewrite_makes_no_second_call(monkeypatch):
    _on(monkeypatch)
    calls = _rw_seq(monkeypatch, [_REDO])
    shown, _, _ = _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}])
    assert shown.strip() == _REDO and len(calls) == 1


# ---- ORW-1737: the kit-only capture of what the check found (setting off by default) ------------------------------------------------------
def _capture_dir(monkeypatch, tmp_path, on):
    from src import llm_trace, settings as st
    monkeypatch.setattr(llm_trace, "_data_dir", lambda: str(tmp_path))
    monkeypatch.setenv("ORWELL_KIT_RUN", "1")
    real = st.get_setting
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: on if k == "game_one_check_capture" else real(k, d))
    return tmp_path / "one-check-capture.jsonl"


def test_the_capture_is_off_by_default_and_writes_nothing(monkeypatch, tmp_path):
    from src import settings as st
    assert st.DEFAULT_SETTINGS["game_one_check_capture"] is False
    _on(monkeypatch)
    f = _capture_dir(monkeypatch, tmp_path, False)
    _rw(monkeypatch, _REDO)
    _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}], owner="oc-cap-off")
    assert not f.exists()


def test_the_capture_records_each_finding_with_the_room_it_was_judged_against(monkeypatch, tmp_path):
    import json
    _on(monkeypatch)
    f = _capture_dir(monkeypatch, tmp_path, True)
    _rw(monkeypatch, _REDO)
    _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}], owner="oc-cap-on")
    rows = [json.loads(x) for x in f.read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["findings"] and rows[0]["findings"][0]["rule"] == "presence-wall"
    fd = rows[0]["findings"][0]
    assert "Bo Lane" in fd["sentence"] and "Bo Lane is not here" in fd["correction"]
    assert rows[0]["room"] == "living-room" and rows[0]["present"] == ["Ana Reed"]


def test_the_capture_also_records_what_the_recheck_found_in_a_rejected_rewrite(monkeypatch, tmp_path):
    import json
    _on(monkeypatch)
    f = _capture_dir(monkeypatch, tmp_path, True)
    _rw(monkeypatch, 'Bo Lane says, "Still here." ' + _REDO)
    _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}], owner="oc-cap-re")
    rows = [json.loads(x) for x in f.read_text().splitlines()]
    assert [r["attempt"] for r in rows][:2] == [0, 1] and "Still here" in rows[1]["findings"][0]["sentence"]


def test_the_capture_never_writes_outside_a_kit_run_even_with_the_setting_on(monkeypatch, tmp_path):
    _on(monkeypatch)
    f = _capture_dir(monkeypatch, tmp_path, True)
    monkeypatch.delenv("ORWELL_KIT_RUN", raising=False)  # a prod process: the setting is saved on, the kit's env var is absent
    _rw(monkeypatch, _REDO)
    _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}], owner="oc-cap-prod")
    assert not f.exists()
    monkeypatch.setenv("ORWELL_KIT_RUN", "0")
    _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}], owner="oc-cap-prod2")
    assert not f.exists()
