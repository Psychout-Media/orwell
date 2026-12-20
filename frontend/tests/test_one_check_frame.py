"""ORW-1249 S1: the frame of the one check (dead code). Invented names only."""
import asyncio
import logging

import pytest

from src import one_check as oc
from src.one_check import CheckContext, Hit

HIDDEN = ["Secret Vote Zed", "PrivateAllianceQ", "agenda-sabotage-Zorp", "hidden-reason-Yy", "Unannounced Evictee Qq"]
STATE = {
    "beatSeq": 7,
    "whereabouts": {"present": [{"name": "Wren Alder"}, {"name": "Bo Kestrel"}]},
    "asleep": [{"name": "Juno Pike"}], "timeOfDay": "evening",
    "eviction": {"evictee": {"name": HIDDEN[4]}},  # decided, NOT marked public
    "ceremony": {"hoh": {"name": "Ida Vance"}, "nominees": [{"name": "Tal Moss"}], "veto": {"decision": {"made": False}}},
    "votes": {"Tal Moss": HIDDEN[0]}, "alliances": [{"name": HIDDEN[1], "members": ["Ida Vance", "Tal Moss"]}],
    "agendas": {"Ida Vance": HIDDEN[2]}, "reasons": {"Tal Moss": HIDDEN[3]},
}
SENT = "Bo Kestrel walks in."


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _clean():
    oc.reset_registry()
    yield
    oc.reset_registry()


def _reader(counter, state=STATE):
    def read(owner):
        counter.append(owner)
        return state
    return read


def _hit(key="", subject="", n=1, span=(0, 20)):
    return Hit(n, span, SENT, key, subject, ("whereabouts",))


def _ok(t, s, c):
    return [_hit("present")]


def _check(ctx, text=SENT, **kw):
    return run(oc.run_check(ctx, text, **kw))


def test_zero_rules_returns_no_findings():
    ctx = CheckContext("u", "game", _reader([]))
    r = _check(ctx, "A quiet room.")
    assert r.result == "pass" and not r.findings and not r.counted and ctx.reads == 0


def test_one_state_read_per_check_none_for_the_second():
    calls = []
    oc.register_rule("r1", "presence", _ok, mode="finding")
    ctx = CheckContext("u", "game", _reader(calls))
    first = _check(ctx)
    assert len(calls) == 1 and first.result == "findings" and first.findings[0].attempt == 0
    second = _check(ctx, "Wren Alder nods. Ok.", attempt=1)
    assert len(calls) == 1 and second.findings[0].attempt == 1 and ctx.reads == 1


def test_default_reader_peeks_then_fetches_once(monkeypatch):
    from src import engine_read_cache, orwell_engine
    seen = []
    monkeypatch.setattr(engine_read_cache, "peek", lambda name, owner, **kw: seen.append(("peek", owner)) or None)

    async def fetch(owner, timeout=None):
        seen.append(("fetch", owner, timeout))
        return dict(STATE)
    monkeypatch.setattr(orwell_engine, "get_game_state_polled", fetch)
    oc.register_rule("r1", "presence", _ok, mode="finding")
    ctx = CheckContext("u", "game")
    assert _check(ctx).result == "findings"
    _check(ctx, SENT, attempt=1)
    assert seen == [("peek", "u"), ("fetch", "u", 1.0)]


def test_cold_cache_then_success_with_a_stub_reader():
    outs = iter([None, dict(STATE)])
    calls = []
    oc.register_rule("r1", "presence", _ok, mode="finding")
    ctx = CheckContext("u", "game", lambda o: calls.append(1) or next(outs))
    assert _check(ctx).result == "findings" and len(calls) == 2
    _check(ctx, SENT, attempt=1)
    assert len(calls) == 2


def test_timeout_then_success_on_retry(monkeypatch):
    monkeypatch.setattr(oc, "READ_TIMEOUT_S", 0.05)
    n = []

    async def read(owner):
        n.append(1)
        if len(n) == 1:
            await asyncio.sleep(1)
        return dict(STATE)
    oc.register_rule("r1", "presence", _ok, mode="finding")
    ctx = CheckContext("u", "game", read)
    assert _check(ctx).result == "findings" and len(n) == 2


def test_two_timeouts_are_state_unreadable_and_the_second_check_reads_nothing(monkeypatch):
    monkeypatch.setattr(oc, "READ_TIMEOUT_S", 0.05)
    n = []

    async def read(owner):
        n.append(1)
        await asyncio.sleep(1)
    oc.register_rule("r1", "presence", _ok, mode="finding")
    ctx = CheckContext("u", "game", read)
    r = _check(ctx)
    assert r.result == "state_unreadable" and not r.findings and len(n) == 2
    assert _check(ctx, SENT, attempt=1).result == "state_unreadable" and len(n) == 2


def test_raising_reader_twice_is_unreadable():
    def boom(o):
        raise RuntimeError("down")
    oc.register_rule("r1", "presence", _ok, mode="finding")
    assert _check(CheckContext("u", "game", boom)).result == "state_unreadable"
    assert _check(CheckContext("u", "game", _reader([], None))).result == "state_unreadable"


def test_count_mode_counts_and_changes_nothing():
    oc.register_rule("c1", "presence", _ok)  # no mode: count
    r = _check(CheckContext("u", "game", _reader([])))
    assert r.result == "pass" and not r.findings and len(r.counted) == 1 and r.counted[0].mode == "count"
    assert oc.stats()["counted"] == {"c1": 1}
    oc.RULE_MODES["c1"] = "finding"  # promotion is a one-line change in the table
    assert _check(CheckContext("u", "game", _reader([]))).result == "findings"


def test_raising_rule_is_contained_and_logged_by_name_only(caplog):
    def boom(t, s, c):
        raise ValueError("Secret text in message Bo Kestrel")
    oc.register_rule("boom", "presence", boom, mode="finding")
    oc.register_rule("ok", "presence", _ok, mode="finding")
    with caplog.at_level(logging.DEBUG):
        r = _check(CheckContext("u", "game", _reader([])))
    assert r.errors == ("boom",) and len(r.findings) == 1 and oc.stats()["errors"] == {"boom": 1}
    log = " ".join(rec.getMessage() for rec in caplog.records)
    assert "boom" in log and "Secret" not in log and "Bo Kestrel" not in log


def _gen_raises(t, s, c):
    yield _hit("present")
    raise ValueError("midway")


MALFORMED = {
    "none-number": lambda t, s, c: [Hit(None, (0, 1), "x")],
    "plain-tuple": lambda t, s, c: [(1, (0, 1), "x", "", "", ())],
    "span-int": lambda t, s, c: [Hit(1, 5, "x")],
    "span-reversed": lambda t, s, c: [Hit(1, (5, 2), "x")],
    "span-outside": lambda t, s, c: [Hit(1, (0, 999), "x")],
    "span-empty": lambda t, s, c: [Hit(1, (3, 3), "x")],
    "bool-number": lambda t, s, c: [Hit(True, (0, 1), "x")],
    "sentence-not-str": lambda t, s, c: [Hit(1, (0, 1), None)],
    "generator-raises-midway": _gen_raises,
    "not-iterable": lambda t, s, c: 5,
}


@pytest.mark.parametrize("mode", ["finding", "count"])
@pytest.mark.parametrize("shape", sorted(MALFORMED))
def test_malformed_rule_output_is_contained_in_both_modes(shape, mode):
    oc.register_rule("bad", "presence", MALFORMED[shape], mode=mode)
    oc.register_rule("good", "presence", _ok, mode="finding")
    r = _check(CheckContext("u", "game", _reader([])))
    assert r.errors == ("bad",) and [f.rule for f in r.findings] == ["good"] and not r.counted
    assert oc.stats()["errors"] == {"bad": 1}


def test_rule_with_unknown_kind_is_contained():
    oc.register_rule("k", "presence", _ok, mode="finding")
    oc._RULES["k"] = oc.Rule("k", "no-such-kind", _ok)
    r = _check(CheckContext("u", "game", _reader([])))
    assert r.errors == ("k",) and not r.findings


def test_a_rule_cannot_mutate_the_snapshot_for_the_next_rule():
    def mut(t, s, c):
        s["beatSeq"] = 999
        return []
    oc.register_rule("a", "presence", mut, mode="finding")
    oc.register_rule("b", "presence", _ok, mode="finding")
    assert _check(CheckContext("u", "game", _reader([]))).findings[0].source[-1] == "beatSeq=7"


def test_casting_runs_nothing():
    oc.register_rule("r1", "presence", _ok, mode="finding")
    ctx = CheckContext("u", "casting", _reader([]))
    assert _check(ctx).result == "inactive" and ctx.reads == 0


def test_correction_values_come_from_the_snapshot_not_from_the_rule():
    oc.register_rule("p", "presence", lambda t, s, c: [_hit("present", "Bo Kestrel")], mode="finding")
    f = _check(CheckContext("u", "game", _reader([]))).findings[0]
    assert f.engine_fact == {"present": ["Wren Alder", "Bo Kestrel"]} and "Bo Kestrel is not here" not in f.correction and "Wren Alder" in f.correction   # ORW-1737: a subject listed present is not called absent
    # a subject that is not in the sentence is ignored
    oc.register_rule("p", "presence", lambda t, s, c: [_hit("present", HIDDEN[0])], mode="finding")
    assert HIDDEN[0] not in _check(CheckContext("u", "game", _reader([]))).findings[0].correction


@pytest.mark.parametrize("kind", oc.FACT_KINDS)
def test_corrections_and_rewrite_prompt_hold_no_hidden_value(kind):
    # a rule may name a key and a subject but has no way to hand over a value
    oc.register_rule("leaky", kind, lambda t, s, c: [_hit("", HIDDEN[0])], mode="finding")
    r = _check(CheckContext("u", "game", _reader([])))
    f = r.findings[0]
    assert set(f.engine_fact) <= set(oc.WHITELIST[kind])
    msgs = oc.rewrite_messages([{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}], SENT, r.findings)
    blob = f.correction + "\n" + str(msgs[-1]["content"]) + repr(f.engine_fact)
    for h in HIDDEN:
        assert h not in blob
    for k in ("votes", "alliances", "agendas", "reasons"):
        assert k not in repr(f.engine_fact)


def test_unannounced_evictee_gets_a_content_free_correction():
    oc.register_rule("ev", "outcome", lambda t, s, c: [_hit("evicted")], mode="finding")
    f = _check(CheckContext("u", "game", _reader([]))).findings[0]
    assert HIDDEN[4] not in f.correction and f.engine_fact == {} and "has not been announced" in f.correction


def test_announced_evictee_and_veto_are_used():
    st = dict(STATE, eviction={"announced": True, "evictee": {"name": "Cy Moor"}},
              ceremony={"veto": {"decision": {"made": True, "used": False}}})
    oc.register_rule("ev", "outcome", lambda t, s, c: [_hit("evicted")], mode="finding")
    oc.register_rule("vt", "outcome", lambda t, s, c: [_hit("veto_decision", n=2)], mode="finding")
    fs = {f.rule: f for f in _check(CheckContext("u", "game", _reader([], st))).findings}
    assert "Cy Moor" in fs["ev"].correction and "not used" in fs["vt"].correction


def test_tool_outcomes_are_read_from_the_context():
    oc.register_rule("t", "result", lambda t, s, c: [_hit("tool_outcome")], mode="finding")
    f = _check(CheckContext("u", "game", _reader([]), tool_outcomes=["Tal Moss was moved to the kitchen"])).findings[0]
    assert "Tal Moss was moved to the kitchen" in f.correction


def test_knowledge_correction_is_content_free():
    assert "Secret" not in oc.build_correction("knowledge", {"present": ["Secret"]}, 3) and "(3)" not in oc.build_correction("knowledge", {}, 3)  # ORW-1383: the rewrite note quotes the sentence; no splitter's number
    assert oc.public_fact("presence", {"present": [{"name": HIDDEN[0]}], "votes": HIDDEN[0]}) == {}


def test_rewrite_messages_flatten_tools_and_name_the_sentence():
    oc.register_rule("r1", "presence", _ok, mode="finding")
    fs = _check(CheckContext("u", "game", _reader([]))).findings
    base = [{"role": "user", "content": "go"}, {"role": "assistant", "content": "", "tool_calls": [{"id": "1"}]}, {"role": "tool", "content": "ok"}]
    out = oc.rewrite_messages(base, "DRAFT", fs)
    assert not any("tool_calls" in m or m["role"] == "tool" for m in out) and base[2]["role"] == "tool"
    assert out[-2] == {"role": "assistant", "content": "DRAFT"} and out[-1]["role"] == "user"
    assert "Bo Kestrel walks in." in out[-1]["content"] and "Wren Alder" in out[-1]["content"] and "Call no tools" in out[-1]["content"]


def test_rewrite_messages_with_no_findings_raises():
    with pytest.raises(ValueError):
        oc.rewrite_messages([{"role": "user", "content": "go"}], "DRAFT", [])


def test_rewrite_note_keeps_its_numbering_when_the_sentence_has_quotes_and_newlines():
    f = oc.Finding("r", "presence", (0, 5), 1, 'He said "hi"\n(2) "x"', {}, (), "c.", "finding", 0)
    note = oc.rewrite_messages([], "D", [f])[-1]["content"]
    assert "\n" not in note and note.count('"') == 2


@pytest.mark.parametrize("present", [["Wren Alder", "Bo Kestrel"], [{"name": "Wren Alder"}, {"name": "Bo Kestrel"}], [{"name": "Wren Alder"}, {"id": "x"}, {"name": "Bo Kestrel"}]])
def test_plain_line_accepts_the_natural_shapes(present):
    line = oc.plain_line({"present": present, "part_of_day": "evening"}, "game")
    assert "Wren Alder and Bo Kestrel are the only ones here" in line and "It is evening." in line


def test_plain_line_single_name_string_and_empty_list():
    assert oc.plain_line({"present": "Bo Kestrel"}) == "Bo Kestrel is the only one here with you right now."
    assert oc.plain_line({"present": []}) == "Nobody else is awake here with you right now."


@pytest.mark.parametrize("facts", [None, {}, {"present": None}, {"present": 5}, {"present": {"name": "x"}}, {"present": [{"id": 1}]}, {"draft": "x"}, {"part_of_day": 3}])
def test_plain_line_says_nothing_when_no_clause_can_be_built(facts):
    assert oc.plain_line(facts, "game") is None


def test_plain_line_drops_a_missing_clause_and_never_invents_quiet():
    assert oc.plain_line({"part_of_day": "evening"}) == "It is evening."
    assert "quiet" not in (oc.plain_line({"part_of_day": "evening", "outcomes": ["Bo won."]}) or "")
    assert oc.plain_line({"outcomes": ["Bo won.", "Cy left"]}) == "Bo won. and Cy left."


def test_plain_line_never_draft_never_hidden_never_casting():
    line = oc.plain_line({"present": ["Wren Alder"], "draft": "Secret Draft Sentence", "votes": HIDDEN[0]}, "game")
    assert "Secret Draft" not in line and HIDDEN[0] not in line and "Wren Alder" in line
    assert oc.plain_line({"present": ["Wren Alder"]}, "casting") is None and oc.plain_line({"present": ["x"]}, None) is None


@pytest.mark.parametrize("mode,hold,on,want", [("casting", True, True, False), (None, True, True, False), (False, True, True, False), ("game", False, True, False),
                                               ("game", True, False, False), ("game", True, True, True), (True, True, True, True)])
def test_one_check_active(monkeypatch, mode, hold, on, want):
    from src import settings as st
    from src import agent_loop
    vals = {"game_hold_until_checked": hold, "game_one_check": on}
    real = st.get_setting
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: vals[k] if k in vals else real(k, d))
    assert agent_loop.one_check_active(mode) is want


def test_setting_defaults_on():
    from src import settings as st
    assert st.DEFAULT_SETTINGS["game_one_check"] is True


def test_hold_off_note_logged_once(monkeypatch, caplog):
    from src import settings as st
    from src import agent_loop
    monkeypatch.setattr(agent_loop, "_ONE_CHECK_NOTE", [False])
    real = st.get_setting
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: {"game_hold_until_checked": False, "game_one_check": True}.get(k, real(k, d)))
    with caplog.at_level(logging.INFO):
        agent_loop.one_check_active("game"); agent_loop.one_check_active("game")
    assert sum("[one-check]" in r.getMessage() for r in caplog.records) == 1


# ORW-1383 (review Z of the frame): small hardening, each pinned.
def test_a_boolean_in_a_list_is_never_printed():
    assert oc._join(["Wren Alder", True, "Bo Kestrel"]) == "Wren Alder and Bo Kestrel"
    assert oc._join([True]) == ""


def test_a_numbered_marker_inside_narrator_text_cannot_read_as_a_second_numbering():
    one = oc._one_line('He said "(2) go" and left (3) times')
    assert "(2)" not in one and "(3)" not in one and "[2]" in one and '"' not in one


def test_the_rewrite_note_numbers_only_its_own_sentences():
    oc.register_rule("w1", "presence", lambda t, s, c: [Hit(1, (0, 12), "Bo walks (2) in.", "present", "Bo Kestrel", ("whereabouts",))], mode="finding")
    r = _check(CheckContext("u", "game", _reader([])), text="Bo walks (2) in.")
    assert r.findings
    msgs = oc.rewrite_messages([{"role": "user", "content": "hi"}], "Bo walks (2) in.", r.findings)
    note = msgs[-1]["content"]
    assert "(1)" in note and "(2)" not in note


def test_one_rule_cannot_flood_the_check_with_hits():
    oc.register_rule("many", "presence", lambda t, s, c: [_hit("present") for _ in range(500)], mode="finding")
    r = _check(CheckContext("u", "game", _reader([])))
    assert len(r.findings) == oc.MAX_HITS_PER_RULE
