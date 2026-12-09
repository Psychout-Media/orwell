"""ORW-1588 (dev turn 141): on a turn the reading read, moveTo was put back into the narrator's tools while its calls are ignored; the model called it every round, wrote nothing, and the player got the canned filler."""
import importlib

importlib.import_module("src.agent_tools")
al = importlib.import_module("src.agent_loop")
af = importlib.import_module("src.act_first")
rt = importlib.import_module("src.reading_turn")


def _names(owner):
    return [(t.get("function") or {}).get("name") for t in al._restore_move_tools_for_act_first([], owner)]


def test_no_move_tool_on_a_read_turn_whose_move_calls_would_be_ignored(monkeypatch):
    monkeypatch.setattr(af, "enabled", lambda: True)
    monkeypatch.setattr(al, "prose_toolless_enabled", lambda: True)
    rt.start_turn("u1588")
    rt.put("u1588", "m", {"outcome": "read", "proposals": [{"kind": "bed"}], "latencyMs": 1})
    assert al._ignore_state_changing_calls([{"name": "moveTo"}], None, "u1588")[0] == [], "the call would be ignored"
    assert _names("u1588") == [], "so it is not offered"


def test_a_failed_reading_still_gets_the_move_tool_back(monkeypatch):
    monkeypatch.setattr(af, "enabled", lambda: True)
    monkeypatch.setattr(al, "prose_toolless_enabled", lambda: True)
    rt.start_turn("u1588")
    rt.put("u1588", "m", {"outcome": "fallback:empty", "proposals": [], "latencyMs": 1})
    assert _names("u1588") == ["moveTo"]
