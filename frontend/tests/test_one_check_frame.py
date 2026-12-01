"""ORW-1249 S1: the frame of the one check (dead code). Invented names only."""
import logging
import pathlib
import re

import pytest

from src import one_check as oc
from src.one_check import CheckContext, Hit

HIDDEN = ["Secret Vote Zed", "PrivateAllianceQ", "agenda-sabotage-Zorp", "hidden-reason-Yy"]
STATE = {
    "beatSeq": 7,
    "whereabouts": {"present": [{"name": "Wren Alder"}, {"name": "Bo Kestrel"}]},
    "asleep": ["Juno Pike"], "timeOfDay": "evening",
    "votes": {"Tal Moss": HIDDEN[0]}, "alliances": [{"name": HIDDEN[1], "members": ["Ida Vance", "Tal Moss"]}],
    "agendas": {"Ida Vance": HIDDEN[2]}, "reasons": {"Tal Moss": HIDDEN[3]},
}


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


def _hit(fact, n=1):
    return Hit(n, (0, 10), "Bo Kestrel walks in.", fact, ("whereabouts",))


def _leaky(text, snap, ctx):
    # a careless rule that hands over EVERYTHING it has read
    return [_hit(dict(snap, present=["Wren Alder"], part_of_day="evening", asleep_here=["Juno Pike"]))]


def test_zero_rules_returns_no_findings():
    ctx = CheckContext("u", "game", _reader([]))
    r = oc.run_check(ctx, "A quiet room.")
    assert r.result == "pass" and not r.findings and not r.counted and ctx.reads == 0


def test_one_state_read_per_check_none_for_the_second():
    calls = []
    oc.register_rule("r1", "presence", lambda t, s, c: [_hit({"present": ["Wren Alder"]})], mode="finding")
    ctx = CheckContext("u", "game", _reader(calls))
    first = oc.run_check(ctx, "Bo Kestrel walks in.")
    assert len(calls) == 1 and first.result == "findings" and first.findings[0].attempt == 0
    second = oc.run_check(ctx, "Wren Alder nods.", attempt=1)
    assert len(calls) == 1 and second.findings[0].attempt == 1 and ctx.reads == 1


def test_default_reader_reads_the_cache_once(monkeypatch):
    from src import engine_read_cache
    seen = []
    monkeypatch.setattr(engine_read_cache, "peek", lambda name, owner, **kw: seen.append((name, owner)) or dict(STATE))
    oc.register_rule("r1", "presence", lambda t, s, c: [], mode="finding")
    ctx = CheckContext("u", "game")
    oc.run_check(ctx, "text."); oc.run_check(ctx, "text.", attempt=1)
    assert seen == [("getGameState", "u")]


def test_unreadable_state_is_its_own_result():
    oc.register_rule("r1", "presence", lambda t, s, c: [_hit({})], mode="finding")
    ctx = CheckContext("u", "game", lambda o: (_ for _ in ()).throw(RuntimeError("down")))
    r = oc.run_check(ctx, "text.")
    assert r.result == "state_unreadable" and not r.findings
    ctx2 = CheckContext("u", "game", _reader([], None))
    assert oc.run_check(ctx2, "text.").result == "state_unreadable"


def test_count_mode_counts_and_changes_nothing():
    oc.register_rule("c1", "presence", lambda t, s, c: [_hit({"present": ["Wren Alder"]})])  # no mode: count
    r = oc.run_check(CheckContext("u", "game", _reader([])), "Bo Kestrel walks in.")
    assert r.result == "pass" and not r.findings and len(r.counted) == 1 and r.counted[0].mode == "count"
    assert oc.stats()["counted"] == {"c1": 1}
    oc.RULE_MODES["c1"] = "finding"  # promotion is a one-line change in the table
    assert oc.run_check(CheckContext("u", "game", _reader([])), "x.").result == "findings"


def test_raising_rule_is_contained_and_logged_by_name_only(caplog):
    def boom(t, s, c):
        raise ValueError("Secret text in message Bo Kestrel")
    oc.register_rule("boom", "presence", boom, mode="finding")
    oc.register_rule("ok", "presence", lambda t, s, c: [_hit({"present": ["Wren Alder"]})], mode="finding")
    with caplog.at_level(logging.DEBUG):
        r = oc.run_check(CheckContext("u", "game", _reader([])), "Bo Kestrel walks in.")
    assert r.errors == ("boom",) and len(r.findings) == 1 and oc.stats()["errors"] == {"boom": 1}
    log = " ".join(rec.getMessage() for rec in caplog.records)
    assert "boom" in log and "Secret" not in log and "Bo Kestrel" not in log


def test_casting_runs_nothing():
    oc.register_rule("r1", "presence", lambda t, s, c: [_hit({})], mode="finding")
    ctx = CheckContext("u", "casting", _reader([]))
    assert oc.run_check(ctx, "text.").result == "inactive" and ctx.reads == 0


@pytest.mark.parametrize("kind", oc.FACT_KINDS)
def test_corrections_and_rewrite_prompt_hold_no_hidden_value(kind):
    oc.register_rule("leaky", kind, _leaky, mode="finding")
    r = oc.run_check(CheckContext("u", "game", _reader([])), "Bo Kestrel walks in.")
    f = r.findings[0]
    assert set(f.engine_fact) <= set(oc.WHITELIST[kind])
    msgs = oc.rewrite_messages([{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}], "Bo Kestrel walks in.", r.findings)
    blob = f.correction + "\n" + "\n".join(str(m["content"]) for m in msgs[-1:])
    for h in HIDDEN:
        assert h not in blob and h not in repr(f.engine_fact)
    for k in ("votes", "alliances", "agendas", "reasons"):
        assert k not in repr(f.engine_fact)


def test_hidden_values_in_whitelisted_keys_of_wrong_type_are_dropped():
    assert oc.public_fact("presence", {"present": [{"name": HIDDEN[0]}], "votes": HIDDEN[0]}) == {}
    assert "Secret" not in oc.build_correction("knowledge", {"present": ["Secret"]}, 3) and "(3)" in oc.build_correction("knowledge", {}, 3)


def test_rewrite_messages_flatten_tools_and_name_the_sentence():
    oc.register_rule("r1", "presence", lambda t, s, c: [_hit({"present": ["Wren Alder"]})], mode="finding")
    fs = oc.run_check(CheckContext("u", "game", _reader([])), "Bo Kestrel walks in.").findings
    base = [{"role": "user", "content": "go"}, {"role": "assistant", "content": "", "tool_calls": [{"id": "1"}]}, {"role": "tool", "content": "ok"}]
    out = oc.rewrite_messages(base, "DRAFT", fs)
    assert not any("tool_calls" in m or m["role"] == "tool" for m in out) and base[2]["role"] == "tool"
    assert out[-2] == {"role": "assistant", "content": "DRAFT"} and out[-1]["role"] == "user"
    assert "Bo Kestrel walks in." in out[-1]["content"] and "Wren Alder" in out[-1]["content"] and "Call no tools" in out[-1]["content"]


@pytest.mark.parametrize("facts", [None, {}, {"present": []}, {"present": ["Wren Alder"], "part_of_day": "evening", "outcomes": ["Bo Kestrel was nominated"]}, {"present": None, "draft": "x"}])
def test_plain_line_never_empty_never_draft(facts):
    line = oc.plain_line(facts, "game")
    assert line and line.strip()
    assert "draft" not in line.lower()


def test_plain_line_ignores_non_whitelisted_keys():
    line = oc.plain_line({"present": ["Wren Alder"], "draft": "Secret Draft Sentence", "votes": HIDDEN[0]}, "game")
    assert "Secret Draft" not in line and HIDDEN[0] not in line and "Wren Alder" in line


def test_plain_line_never_runs_for_casting():
    assert oc.plain_line({"present": ["Wren Alder"]}, "casting") is None and oc.plain_line({}, None) is None


@pytest.mark.parametrize("mode,hold,on,want", [("casting", True, True, False), (None, True, True, False), (False, True, True, False), ("game", False, True, False),
                                               ("game", True, False, False), ("game", True, True, True), (True, True, True, True)])
def test_one_check_active(monkeypatch, mode, hold, on, want):
    from src import settings as st
    from src import agent_loop
    vals = {"game_hold_until_checked": hold, "game_one_check": on}
    real = st.get_setting
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: vals[k] if k in vals else real(k, d))
    assert agent_loop.one_check_active(mode) is want


def test_setting_defaults_off():
    from src import settings as st
    assert st.DEFAULT_SETTINGS["game_one_check"] is False


def test_hold_off_note_logged_once(monkeypatch, caplog):
    from src import settings as st
    from src import agent_loop
    monkeypatch.setattr(agent_loop, "_ONE_CHECK_NOTE", [False])
    real = st.get_setting
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: {"game_hold_until_checked": False, "game_one_check": True}.get(k, real(k, d)))
    with caplog.at_level(logging.INFO):
        agent_loop.one_check_active("game"); agent_loop.one_check_active("game")
    assert sum("[one-check]" in r.getMessage() for r in caplog.records) == 1


def test_module_unreachable_from_the_turn_path():
    """Removed by S2, which wires the check into the loop."""
    root = pathlib.Path(__file__).resolve().parents[1]
    pat = re.compile(r"(import\s+one_check\b|src\.one_check\b|from\s+src\s+import[^\n]*\bone_check\b|from\s+\.\s*import[^\n]*\bone_check\b|one_check_rules)")
    files = [root / "src" / "agent_loop.py"] + sorted((root / "routes").glob("*.py"))
    assert len(files) > 3
    assert [f.name for f in files if pat.search(f.read_text())] == []
