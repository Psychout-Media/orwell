"""ORW-899 (the ORW-860 follow-ups). (1) The model-facing recordInteraction schema advertises `promise` and the tool forwards it (closed kinds only), through the real tool path of a whole game turn with a stub
narrator. (2) No phrase gate stands in front of a promise: the first-person regex pre-filter is gone, and the plan checker commits a bare reassurance the plan proposed. The turn reading (ORW-1294) already disposed this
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


def test_no_phrase_gate_stands_in_front_of_a_promise():
    from src import agent_loop as al, plan_commit as pc
    assert not hasattr(al, "_player_message_commits") and not hasattr(al, "_PROMISE_COMMIT_RE")
    view = {"awake": [T_ID], "present": [{"id": T_ID}], "earshot_out": []}
    out = pc._pledge({"promise": {"what": "no-nominate"}}, "Relax, you are fine this week.", view, [T_ID], {T_ID}, [], [])
    assert out == {"promise": {"what": "no-nominate"}}
