"""ORW-1249 S2, review AA fixes: every release of the held reply goes through the check; the snapshot holds every field the two predicates read; unmapped facts never become findings and claim commit runs
under the setting; a rewrite meets the rules that still delete; prose after the check is cut as today; an unreadable state stores no narrator row; the plain line carries public tool outcomes. Invented names."""
import ast
import asyncio
import json
import re

import pytest

from test_a2_presence_wall import _house, _state
from test_one_check_wired import BOARD, CALLS, PLAIN, _delta_frames, _metrics, _on, _rw  # noqa: F401
from test_orw408_sentence_rewrite import CLEAN_A, TAIL, OR_URL
from test_orw1235_whole_reply import _PHANTOM, _REDO, _frames, _route_text

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off"), pytest.mark.usefixtures("converted_rules_promoted")]
TWO = CALLS + CALLS


@pytest.fixture(autouse=True)
def _clean():
    from src import guard_cuts, one_check
    one_check.reset_registry()
    guard_cuts.reset_for_tests()
    yield
    one_check.reset_registry()
    guard_cuts.reset_for_tests()


def _drive2(monkeypatch, rounds, state=BOARD, user="I wait.", owner="oc2r", max_tool_calls=0, exec_fn=None, max_rounds=3, noted=None):
    """The real loop with a stub model and engine. A round script may carry `deltas`, `calls`, and `raw` (raw SSE chunks sent after the deltas)."""
    from src import agent_loop as al
    from src import engine_read_cache as erc
    from src import orwell_engine as oe
    import src.llm_core as lc
    import src.tool_index as ti
    from routes import chat_helpers as ch
    monkeypatch.delenv("ORWELL_GAME_BUILD", raising=False)
    monkeypatch.setenv("ORWELL_PREDISPLAY_REWRITE", "1")
    monkeypatch.setattr(ti, "get_tool_index", lambda: None)
    monkeypatch.setattr(erc, "peek", lambda name, u, max_age_s=30.0, fields=None: ({k: v for k, v in state.items() if fields is None or k in fields} if state else None))
    monkeypatch.setattr(oe, "_RETRY_ATTEMPTS", 0)

    async def board(user=None, timeout=None):
        return dict(state) if state else {}
    monkeypatch.setattr(oe, "get_game_state", board)

    async def fake_status(user=None):
        return {"timeOfDay": "morning", "pending": None, "started": True}
    monkeypatch.setattr(oe, "game_status", fake_status)
    scripts = list(rounds)
    runs = []

    async def fake_stream(candidates, messages, **kwargs):
        sc = scripts.pop(0) if scripts else {"deltas": ["done."]}
        for d in sc.get("deltas", []):
            yield f'data: {json.dumps({"delta": d})}\n\n'
        for raw in sc.get("raw", []):
            yield raw
        if sc.get("calls"):
            yield f'data: {json.dumps({"type": "tool_calls", "calls": sc["calls"]})}\n\n'
        yield "data: [DONE]\n\n"
    monkeypatch.setattr(al, "stream_llm_with_fallback", fake_stream)

    async def fake_llm(*a, **k):
        return ""
    monkeypatch.setattr(lc, "llm_call_async", fake_llm)

    async def fake_exec(block, **kw):
        runs.append(block.tool_type)
        if exec_fn:
            return block.tool_type, exec_fn(block)
        return block.tool_type, {"output": "{}", "exit_code": 0}
    monkeypatch.setattr(al, "execute_tool_block", fake_exec)
    if noted is not None:
        monkeypatch.setattr(al, "_note_counter", lambda owner, name, n=1: noted.append(name))
    real = al.stream_agent_loop

    def wrapped(*a, **k):
        if max_tool_calls:
            k["max_tool_calls"] = max_tool_calls
        return real(*a, **k)
    monkeypatch.setattr(al, "stream_agent_loop", wrapped)

    async def go():
        out = []
        async for chunk in al.stream_agent_loop(OR_URL, "z-ai/glm-4.7", [{"role": "system", "content": "narrator"}, {"role": "user", "content": user}],
                                               max_rounds=max_rounds, game_mode="game", owner=owner, pinned_tools={"advanceGame"}):
            out.append(chunk)
        return out
    try:
        chunks = asyncio.get_event_loop().run_until_complete(go())
    finally:
        ch._LAST_FRAMED_BEAT_KEY.pop(owner, None)
    return _route_text(chunks), chunks, runs


# ---- HIGH 1: every ending releases the held reply through the check ------------------------------------------------------------------------
def _assert_checked(monkeypatch, shown, calls, rewrite):
    assert "never gone" not in shown and CLEAN_A.strip() not in shown, shown
    assert len(calls) == 1 and rewrite in shown, (calls, shown)


def test_a_turn_ended_by_the_round_cap_is_checked(monkeypatch):
    _on(monkeypatch)
    calls = _rw(monkeypatch, _REDO)
    shown, chunks, _ = _drive2(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM], "calls": CALLS}, {"deltas": ["The hall hums. "], "calls": CALLS}, {"deltas": ["Later. "], "calls": CALLS}])
    assert any('"rounds_exhausted"' in c for c in chunks)
    _assert_checked(monkeypatch, shown, calls, _REDO)


def test_a_turn_ended_by_the_tool_budget_is_checked(monkeypatch):
    _on(monkeypatch)
    calls = _rw(monkeypatch, _REDO)
    shown, chunks, _ = _drive2(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM], "calls": TWO}], max_tool_calls=1)
    assert any('"budget_exceeded"' in c for c in chunks)
    _assert_checked(monkeypatch, shown, calls, _REDO)


def test_a_turn_ended_by_ask_user_is_checked_and_keeps_its_question(monkeypatch):
    _on(monkeypatch)
    calls = _rw(monkeypatch, _REDO)
    ask = [{"name": "ask_user", "arguments": json.dumps({"question": "Which door do you take?", "options": ["left", "right"]})}]
    shown, chunks, _ = _drive2(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM], "calls": ask}], exec_fn=lambda b: {"output": "{}", "exit_code": 0, "ask_user": {"question": "Which door do you take?", "options": ["left", "right"]}})
    assert any('"ask_user"' in c for c in chunks)
    _assert_checked(monkeypatch, shown, calls, _REDO)
    assert "Which door do you take?" in shown


def test_a_turn_with_an_outage_pause_after_earlier_prose_is_checked(monkeypatch):
    from src import agent_loop as al
    _on(monkeypatch)
    calls = _rw(monkeypatch, _REDO)
    pause = 'data: {"type": "narrator_paused", "reason": "outage", "message": "x"}\n\n'
    shown, chunks, _ = _drive2(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM], "calls": CALLS}, {"raw": [pause]}])
    assert "never gone" not in shown and CLEAN_A.strip() not in shown and len(calls) == 1 and _REDO in shown
    assert al._NARRATOR_AWAY_MIDTURN_LINE in shown or al._NARRATOR_AWAY_LINE in shown


def test_every_release_of_the_held_text_is_covered():
    """The hold releases its text in `_flush`, called from feed (metrics / [DONE]) and finish; the loop emits metrics and [DONE] only after the loop. The check runs before each: in the final round, after the loop."""
    import inspect
    from src import agent_loop as al
    src = inspect.getsource(al._stream_agent_loop_impl)
    assert src.count("async for _oc_evt in _oc_check()") == 2
    assert src.index("if _oc_on and not _oc_done:  # ORW-1249: every other way") < src.index("# BEAT-SIGNATURE CHECKPOINT")


# ---- HIGH 2: the snapshot ----------------------------------------------------------------------------------------------------------------
def _read_keys(path, names):
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    src = (root / path).read_text()
    out = set()
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in names:
            out |= set(re.findall(r'(?:state|st|snap)(?:\.get\(|\[)\s*["\'](\w+)["\']', ast.get_source_segment(src, n)))
    return out


def test_the_snapshot_holds_every_top_level_field_the_two_predicates_read():
    from src import one_check as oc
    from src import predisplay_check as pd
    read = (_read_keys("routes/chat_helpers.py", {"_presence_facts"}) | _read_keys("src/predisplay_check.py", {"conflict_details", "sleeper_room_conflict", "deal_conflict", "_people", "_deal_status_with", "_deals_held_line"})
            | _read_keys("src/claim_commit.py", {"claim_conflicts", "_holds"}))
    have = set(pd._STATE_FIELDS) | set(oc._SNAPSHOT_FIELDS)
    assert "walkedIn" in read and not (read - have), read - have


@pytest.mark.parametrize("text", ["Bo Lane mutters an excuse and slips out the door.", "Bo Lane stands up from the couch and leaves."])
def test_the_walk_out_exemption_holds_through_the_real_field_filter(monkeypatch, text):
    from src import engine_read_cache as erc
    from src import one_check_turn as oct
    board = dict(_state("living-room", present=["Ana Reed"], house=_house(active=["Ana Reed", "Bo Lane", "Cy Moss"])), walkedIn={"room": "living-room", "reactions": [{"name": "Bo Lane", "line": "makes an excuse", "left": True}]})
    monkeypatch.setattr(erc, "peek", lambda name, u, max_age_s=30.0, fields=None: {k: v for k, v in board.items() if fields is None or k in fields})  # ONLY the fields asked for
    calls = []

    async def rewrite(msgs):
        calls.append(msgs)
        return "x"
    v = asyncio.run(oct.check_turn("o", text, messages=[{"role": "user", "content": "hi"}], rewrite=rewrite))
    assert v.result == "pass" and calls == []
    v = asyncio.run(oct.check_turn("o", 'Cy Moss says, "I was never gone." ', messages=[{"role": "user", "content": "hi"}], rewrite=rewrite))
    assert v.rules == ("presence-wall",), "the same board still catches a real placement"


# ---- HIGH 2: parity between the per-chunk path (setting off) and the check (setting on) -------------------------------------------------------
def _parity_texts():
    from _chunk_invariance_corpus import CORPUS
    from test_one_check_wired import _off_scenarios
    texts = [t for _k, t, casting in CORPUS if not casting]
    for _n, rounds in _off_scenarios():
        texts.append(" ".join(d for r in rounds for d in r["deltas"]))
    texts += [CLEAN_A + _PHANTOM + TAIL, 'Ana Reed pours the tea. "I was never gone. I was right here," Bo Lane says, "the whole night." ', "Sleeper Role walks into the kitchen. It's 8:15 in the morning. The night wears on."]
    return texts


def _names_in(text):
    return list(dict.fromkeys(re.findall(r"\b[A-Z][a-z]{2,}(?: [A-Z][a-z]{2,})?\b", text)))[:6]


def test_parity_the_walls_report_equals_what_the_per_chunk_wall_removes(monkeypatch):
    from routes import chat_helpers as ch
    cuts = []
    monkeypatch.setattr(ch, "_record_guard_cut", lambda rule, part, user=None, **k: cuts.append(part))
    for text in _parity_texts():
        names = [n for n in _names_in(text) if " " in n] or ["Bo Lane"]
        board = _state("living-room", present=["Ana Reed"], house=_house(active=["Ana Reed"] + names))
        cuts.clear()
        asyncio.run(ch.screen_presence_wall("u", text, state=board))
        rep = []
        out = asyncio.run(ch.screen_presence_wall("u", text, state=board, report=rep))
        assert out == text and [r[1] for r in rep] == cuts, text
        for off, sent, _who, _n in rep:
            assert text[off:off + len(sent)] == sent


def test_parity_the_predisplay_scan_equals_what_the_per_chunk_flush_drops(monkeypatch):
    from src import engine_read_cache as erc
    from src import predisplay_check as pd
    from src.one_check_rules.predisplay import scan_facts
    for text in _parity_texts():
        names = _names_in(text)
        state = {"asleep": [{"name": n} for n in names[:2]], "timeOfDay": "evening", "daySchedule": {"next": "nominations", "tomorrow": True}}
        monkeypatch.setattr(erc, "peek", lambda name, u, max_age_s=30.0, fields=None, _s=state: dict(_s))
        _kept, dropped = pd.drop_conflicting_sentences(text, "u")
        assert {s for _n, _o, s, _c in scan_facts(text, state, "u")} == set(dropped), text


# ---- HIGH 3: defaults, and claim commit under the setting -------------------------------------------------------------------------------------
def test_a_fact_id_the_table_does_not_list_is_count_mode_never_a_finding():
    from src import one_check as oc
    from src.one_check_rules import predisplay as p
    from src.one_check_rules import register_all
    oc.reset_registry()
    register_all()
    assert oc.rule_mode("predisplay-other") == oc.MODE_COUNT and "result" not in p.KINDS
    assert all(oc.rule_mode("predisplay-" + k) == oc.MODE_FINDING for k in p.KINDS)
    assert p.KIND["claim-bed"] == "bed-claim" and p.KIND["player-room"] == "room-claim"  # ORW-1299: the bed and room claims are findings now
    assert p.KIND.get("claim-alliance") is None and p.KIND.get("some-future-fact") is None


def test_claim_commit_runs_under_the_setting_and_the_claim_is_not_written_out_of_the_reply(monkeypatch):
    _on(monkeypatch)
    calls = _rw(monkeypatch, "never used")
    state = {"timeOfDay": "night", "asleep": [], "whereabouts": {"room": "bedroom-a", "roomNames": {}, "present": [], "bedLayout": {"singles": 2, "doubles": 0}}, "beatSeq": 4}
    draft = "You claim the single bed by the window. Rowan frowns."
    shown, chunks, runs = _drive2(monkeypatch, [{"deltas": [draft]}], state=state, user="I claim a single bed in here.")
    assert runs == ["claimBed"], "the engine commits the player's own request"
    assert calls == [] and shown.strip() == draft, "the claim facts are not findings: the reply is released as written"
    assert any('"claimBed"' in c and "tool_start" in c for c in chunks)


def test_a_bed_claim_with_no_request_is_a_finding_and_is_rewritten_against_the_real_state(monkeypatch):
    """ORW-1299: no request, no commit, the engine holds no bed: the claim is a finding of the check and the rewrite is asked for with the engine's own beds."""
    _on(monkeypatch)
    calls = _rw(monkeypatch, "The beds stand empty by the window. Rowan watches.")
    state = {"timeOfDay": "night", "asleep": [], "whereabouts": {"room": "bedroom-a", "roomNames": {}, "present": [], "bedLayout": {"singles": 2, "doubles": 0}, "beds": [{"name": "the bed by the window"}]}, "beatSeq": 4}
    shown, _c, runs = _drive2(monkeypatch, [{"deltas": ["You grab the bunk by the door as Rowan watches."]}], state=state, user="Hello everyone.")
    assert runs == [] and len(calls) == 1 and "bunk" not in shown
    note = str(calls[0][-1]["content"])
    assert "does not hold a bed" in note and "the bed by the window" in note


# ---- HIGH 4: the rewrite meets the rules that still delete ----------------------------------------------------------------------------------------
def test_a_rewrite_is_handled_by_a_still_deleting_rule_exactly_as_a_draft_is(monkeypatch):
    from src import agent_loop as al

    async def wall(text, owner, **kw):
        return " ".join(x for x in re.split(r"(?<=[.!?])\s+", text) if "SEALED" not in x)
    monkeypatch.setattr(al, "_knowledge_wall_guard", wall)
    _on(monkeypatch)
    _rw(monkeypatch, "Ana Reed waits. The SEALED line is here. The kettle clicks.")
    shown, _, _ = _drive2(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}])
    assert "SEALED" not in shown and shown.strip() == "Ana Reed waits. The kettle clicks."
    _rw(monkeypatch, "")  # and a draft is handled the same way
    shown, _, _ = _drive2(monkeypatch, [{"deltas": ["Ana Reed waits. The SEALED line is here. The kettle clicks."]}])
    assert shown.strip() == "Ana Reed waits. The kettle clicks."


def test_a_rewrite_that_a_still_deleting_rule_empties_gives_the_plain_line(monkeypatch):
    from src import agent_loop as al

    async def wall(text, owner, **kw):
        return "" if "Ana Reed waits." in text else text
    monkeypatch.setattr(al, "_knowledge_wall_guard", wall)
    _on(monkeypatch)
    _rw(monkeypatch, "Ana Reed waits.")
    shown, _, _ = _drive2(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}])
    assert shown.strip() == PLAIN


# ---- MEDIUM: prose after the check point ---------------------------------------------------------------------------------------------------------
def test_prose_after_the_check_is_cut_by_the_converted_rules_as_today_and_counted(monkeypatch):
    from src import agent_loop as al
    _on(monkeypatch)
    _rw(monkeypatch, "never used")
    noted = []
    monkeypatch.setattr(al, "_ADVANCE_PHASES", set(al._ADVANCE_PHASES) | {None, ""})
    monkeypatch.setattr(al._gates, "want_advance", lambda **k: not noted.count("nudged") and not noted.append("nudged"))
    shown, _c, _r = _drive2(monkeypatch, [{"deltas": [CLEAN_A]}, {"deltas": ["Ana Reed nods. ", _PHANTOM, TAIL]}], noted=noted)
    assert "prose-after-check" in noted
    assert "never gone" not in shown, "the wall acts in its original cutting mode once the check has run"


# ---- MEDIUM 6: O3, no narrator row -----------------------------------------------------------------------------------------------------------------
def test_an_unreadable_state_pause_asks_the_route_to_save_no_narrator_row(monkeypatch):
    from pathlib import Path
    from src import orwell_engine as oe
    _on(monkeypatch)
    _rw(monkeypatch, _REDO)

    async def down(*a, **k):
        raise RuntimeError("engine down")
    monkeypatch.setattr(oe, "get_game_state_polled", down)
    shown, chunks, _ = _drive2(monkeypatch, [{"deltas": [CLEAN_A, TAIL]}], state=None)
    ev = [json.loads(c[6:]) for c in chunks if c.startswith('data: {"type": "narrator_paused"')]
    assert len(ev) == 1 and ev[0]["no_row"] is True and shown.strip().startswith("The feed has gone dark")
    route = (Path(__file__).resolve().parents[1] / "routes" / "chat_routes.py").read_text()
    i = route.index("if _no_row_pause:\n")
    assert 'full_response = ""' in route[i:i + 300] and "_no_row_pause = _no_row_pause or bool(data.get(\"no_row\"))" in route


# ---- off path: the check is never called with the setting off ----------------------------------------------------------------------------------------
def test_with_the_setting_off_the_check_is_never_called_across_the_off_path_corpus(monkeypatch):
    from src import one_check, one_check_turn
    from test_one_check_wired import _chunk_corpus, _off_scenarios, _run
    seen = []

    async def spy(*a, **k):
        seen.append(1)
        raise AssertionError("run_check called with the setting off")
    monkeypatch.setattr(one_check, "run_check", spy)
    monkeypatch.setattr(one_check_turn, "check_turn", spy)
    _on(monkeypatch, False)
    for _name, rounds in _off_scenarios() + [(k, [{"deltas": [t]}]) for k, t in _chunk_corpus()]:
        _run(monkeypatch, [dict(r) for r in rounds], redo=_REDO)
    assert seen == []


# ---- tool outcomes in the plain line ---------------------------------------------------------------------------------------------------------------
def test_the_plain_line_carries_public_tool_outcomes_from_whitelisted_fields_only():
    from src import one_check_turn as oct
    ev = [{"tool": "moveTo", "command": json.dumps({"room": "kitchen", "secret": "HiddenVote-Zed", "agenda": "HiddenAgenda-Q"}), "exit_code": 0, "output": "HIDDEN OUTPUT"},
          {"tool": "makeDeal", "command": json.dumps({"partner": "Bo Kestrel", "terms": "HiddenTerms"}), "exit_code": 0},
          {"tool": "moveTo", "command": json.dumps({"room": "attic"}), "exit_code": 1}, {"tool": "turnIn", "command": "{}", "exit_code": 0}]
    outs = oct.tool_outcomes(ev)
    assert outs == ["You went to the kitchen.", "You turned in for the night."]
    sent = []

    async def rewrite(msgs):
        sent.append(msgs)
        return ""
    state = {"whereabouts": {"present": [{"name": "Wren Alder"}]}, "asleep": [{"name": "Juno Pike"}]}
    v = asyncio.run(oct.check_turn("o", 'Juno Pike says, "Morning." ', messages=[{"role": "user", "content": "x"}], rewrite=rewrite, tool_events=ev, reader=lambda o: state))
    assert v.result == "plain" and "You went to the kitchen." in v.text and "Wren Alder is the only one here" in v.text
    blob = json.dumps(sent) + v.text
    assert not any(h in blob for h in ("HiddenVote-Zed", "HiddenAgenda-Q", "HIDDEN OUTPUT", "HiddenTerms", "Bo Kestrel", "attic"))


# ---- second pass: N1 ask_user question, N2 fresh player-voice state, N3 outcomes after the commit, multi-round rewrite ------------------------------------
ASK = [{"name": "ask_user", "arguments": json.dumps({"question": "Q", "options": ["a", "b"]})}]


def _ask_exec(q):
    return lambda b: {"output": "{}", "exit_code": 0, "ask_user": {"question": q, "options": ["a", "b"]}}


def test_n1_a_question_that_holds_the_finding_is_not_re_attached_after_a_plain_line(monkeypatch):
    _on(monkeypatch)
    _rw(monkeypatch, "")
    q = 'Bo Lane says, "I was never gone." Who gets your vote?'
    shown, _c, _r = _drive2(monkeypatch, [{"deltas": [CLEAN_A], "calls": ASK}], exec_fn=_ask_exec(q))
    assert shown.strip() == PLAIN and "never gone" not in shown and "Who gets your vote" not in shown


def test_n1_a_clean_question_is_kept_after_a_rewrite_that_does_not_ask_and_not_doubled_when_it_does(monkeypatch):
    _on(monkeypatch)
    _rw(monkeypatch, _REDO)
    shown, _c, _r = _drive2(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM], "calls": ASK}], exec_fn=_ask_exec("Which door do you take?"))
    assert shown.strip() == _REDO + "\n\nWhich door do you take?"
    _rw(monkeypatch, _REDO + " Which door will you take?")
    shown, _c, _r = _drive2(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM], "calls": ASK}], exec_fn=_ask_exec("Which door do you take?"))
    assert shown.count("?") == 1


def test_n1_the_dropped_question_is_counted(monkeypatch):
    _on(monkeypatch)
    _rw(monkeypatch, _REDO)
    noted = []
    q = 'Bo Lane says, "Pick one." Which door?'
    shown, _c, _r = _drive2(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM], "calls": ASK}], exec_fn=_ask_exec(q), noted=noted)
    assert shown.strip() == _REDO and "one-check-question-dropped" in noted


def test_n2_the_rewrite_pass_gets_a_fresh_player_voice_state(monkeypatch):
    from src import agent_loop as al
    states = []
    real = al._player_voice_guard

    async def spy(text, owner, msg, state, in_quote=False, **kw):  # ORW-1253: oc_defer passes through
        states.append(state)
        return await real(text, owner, msg, state, in_quote, **kw)
    monkeypatch.setattr(al, "_player_voice_guard", spy)
    _on(monkeypatch)
    _rw(monkeypatch, _REDO)
    _drive2(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}])
    drafts = [s for s in states[:-1] if s is not None]
    last = states[-1]
    if last is not None and drafts:
        assert all(last is not d for d in drafts)
        assert not last.__dict__.get("dropping_quote") and not last.__dict__.get("after_first_person")


def test_n3_the_plain_line_after_a_claim_commit_voices_what_the_player_just_took(monkeypatch):
    _on(monkeypatch)
    _rw(monkeypatch, "")
    state = dict(_state("bedroom-a", present=[], house=_house(active=["Ana Reed", "Bo Lane"])), timeOfDay="night", asleep=[], beatSeq=4)
    state["whereabouts"].update({"roomNames": {}, "bedLayout": {"singles": 2, "doubles": 0}})
    shown, _c, runs = _drive2(monkeypatch, [{"deltas": ['You claim the single bed by the window. Bo Lane says, "Sleep well." ']}], state=state, user="I claim a single bed in here.")
    assert runs == ["claimBed"] and "You took a bed." in shown, shown


def test_a_two_prose_round_turn_with_a_finding_in_round_one_is_rewritten_whole(monkeypatch):
    from routes import chat_helpers as ch
    _on(monkeypatch)
    whole = "Ana Reed nods and signs the form.\n\nEverything is on file."
    calls = _rw(monkeypatch, whole)
    shown, chunks, runs = _drive2(monkeypatch, [{"deltas": ["Ana Reed nods. ", _PHANTOM], "calls": CALLS}, {"deltas": ["Everything is on file."]}])
    assert shown.strip() == whole and runs == ["advanceGame"] and len(calls) == 1
    hist = calls[0]
    assert hist[-2] == {"role": "assistant", "content": ('Ana Reed nods. ' + _PHANTOM.strip() + "\n\nEverything is on file.")}, "the draft is both rounds, joined as they are stored"
    m = _metrics(chunks)
    assert ch._round_join_exact(m["round_texts"]) == shown.strip() and len(m["round_texts"]) == 2
    assert [e["round"] for e in m["tool_events"]] == [1] and m["tool_events"][0]["tool"] == "advanceGame", "the tool event keeps its round"
    md = {"round_texts": list(m["round_texts"]), "tool_events": m["tool_events"]}
    ch._reconcile_round_texts(md, shown.strip(), "oc2r")
    assert md["round_texts"] == m["round_texts"], "reload equals live"


@pytest.fixture(autouse=True)
def _orw1297_world_first_off(monkeypatch):
    """ORW-1297 slice 2: under world first the schedule moves the weekly beats and these narrator-advance belts stand down (pinned in test_orw1297_s2_belts_stand_down.py). This file pins the belt itself, so it runs with world first off."""
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "0")
