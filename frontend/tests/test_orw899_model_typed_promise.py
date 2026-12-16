"""ORW-899 (the ORW-860 follow-ups). (1) The model-facing recordInteraction schema advertises `promise` and the tool forwards it (closed kinds only), through the real tool path of a whole game turn with a stub
narrator. The turn reading (ORW-1294) already disposed this
message's promise => the tool's own player promise is not written a second time. Roles only."""
import json

import pytest

from test_one_check_wired import _on, _rw  # noqa: F401
from test_one_check_wired_review import _drive2
from test_orw1313_shown_promise_real_loop import STATE, T_ID, _RealToolPath, engine_writes  # noqa: F401

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off"), pytest.mark.usefixtures("converted_rules_promoted")]

LINE = "He leans across the counter and says it plainly, and she nods."


@pytest.fixture(autouse=True)
def _reading_call_off(monkeypatch):
    monkeypatch.setenv("ORWELL_READING_CALL", "0")


def _ri(promise):
    return [{"name": "recordInteraction", "arguments": json.dumps({"content": "The player gave their word.", "withIds": [T_ID], "promise": promise})}]


def test_the_schema_advertises_promise_with_the_closed_kinds():
    from src import agent_loop as al
    from src.tool_schemas import FUNCTION_TOOL_SCHEMAS
    ri = next(t for t in FUNCTION_TOOL_SCHEMAS if (t.get("function") or t).get("name") == "recordInteraction")
    props = (ri.get("function") or ri)["parameters"]["properties"]["promise"]["properties"]
    assert tuple(props["what"]["enum"]) == al._PROMISE_WHATS


def test_a_promise_the_model_records_reaches_the_engine_with_the_scene(monkeypatch, engine_writes):
    scenes, _held = engine_writes
    _on(monkeypatch, on=False)
    _drive2(_RealToolPath(monkeypatch, scenes), [{"deltas": [LINE], "calls": _ri({"what": "no-nominate"})}, {"deltas": []}], state=STATE, owner="o899-1")
    assert scenes and scenes[0].get("promise") == {"what": "no-nominate"}


def test_a_kind_outside_the_closed_set_is_dropped_never_coerced(monkeypatch, engine_writes):
    scenes, _held = engine_writes
    _on(monkeypatch, on=False)
    _drive2(_RealToolPath(monkeypatch, scenes), [{"deltas": [LINE], "calls": _ri({"what": "cross-my-heart"})}, {"deltas": []}], state=STATE, owner="o899-2")
    assert scenes and "promise" not in scenes[0]


def test_the_reading_already_disposed_this_promise_so_the_tool_does_not_write_it_twice(monkeypatch, engine_writes):
    from src import agent_loop as al
    scenes, _held = engine_writes
    _on(monkeypatch, on=False)
    monkeypatch.setattr(al, "_reading_promised", lambda owner, text=None: True)
    _drive2(_RealToolPath(monkeypatch, scenes), [{"deltas": [LINE], "calls": _ri({"what": "no-nominate"})}, {"deltas": []}], state=STATE, owner="o899-3")
    assert scenes and "promise" not in scenes[0]


def test_a_houseguests_promise_to_the_player_is_not_dropped_by_the_readings_mark(monkeypatch, engine_writes):
    from src import agent_loop as al
    scenes, _held = engine_writes
    _on(monkeypatch, on=False)
    monkeypatch.setattr(al, "_reading_promised", lambda owner, text=None: True)
    _drive2(_RealToolPath(monkeypatch, scenes), [{"deltas": [LINE], "calls": _ri({"what": "no-nominate", "by": T_ID})}, {"deltas": []}], state=STATE, owner="o899-4")
    assert scenes and scenes[0].get("promise") == {"what": "no-nominate", "from": T_ID}


def _corpus():
    import importlib.util, os
    spec = importlib.util.spec_from_file_location("_rc899", os.path.join(os.path.dirname(__file__), "_reading_corpus.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _props(row, voiced="pledge", conditional=False):
    w = row["promise"]["what"][0]
    return [{"kind": "promise", "targets": {"ids": row["promise"]["ids"]}, "words": row["text"], "promise": {"voiced": voiced, "what": w, "conditional": conditional}}]


def test_the_promise_rows_cover_bare_reassurances_and_the_near_misses_that_must_not_commit():
    rows = _corpus().promise_rows()
    commit = [r for r in rows if r["promise"]]
    miss = [r for r in rows if not r["promise"]]
    assert len(commit) >= 12 and len(miss) >= 18
    assert any(len(r["promise"]["what"]) > 1 for r in commit), "a bare reassurance may read as either kind"
    texts = " ".join(r["text"].lower() for r in miss)
    assert "if i win" in texts and "might not" in texts and "i'll try" in texts, "conditional and hedged near misses"


def test_the_promise_score_counts_a_false_pledge_as_a_wrong_commit_and_a_missed_promise_as_missed():
    c = _corpus()
    rows = c.promise_rows()
    perfect = [_props(r) if r["promise"] else [{"kind": "talk", "targets": {"ids": []}}] for r in rows]
    ok = c.promise_score_rows(rows, perfect)
    assert ok["rate"] == 1.0 and ok["wrongCommits"] == 0 and ok["missed"] == []
    near = next(i for i, r in enumerate(rows) if not r["promise"])
    bad = list(perfect)
    bad[near] = [{"kind": "promise", "targets": {"ids": ["npc:1"]}, "promise": {"voiced": "pledge", "what": "no-nominate"}}]
    assert c.promise_score_rows(rows, bad)["wrong"] == [near]
    for voiced, cond in (("view", False), ("in-return", False), ("not-own", False), ("pledge", True)):  # none of these is recorded, so none is a false pledge
        soft = list(perfect)
        soft[near] = [{"kind": "promise", "targets": {"ids": ["npc:1"]}, "promise": {"voiced": voiced, "what": "no-nominate", "conditional": cond}}]
        assert c.promise_score_rows(rows, soft)["wrongCommits"] == 0
    miss = next(i for i, r in enumerate(rows) if r["promise"])
    lost = list(perfect)
    lost[miss] = _props(rows[miss], voiced="view")
    s = c.promise_score_rows(rows, lost)
    assert s["missed"] == [miss] and s["wrongCommits"] == 0
    other = list(perfect)
    other[miss] = [{"kind": "promise", "targets": {"ids": ["npc:6"]}, "promise": {"voiced": "pledge", "what": rows[miss]["promise"]["what"][0]}}]
    assert c.promise_score_rows(rows, other)["wrong"] == [miss]
