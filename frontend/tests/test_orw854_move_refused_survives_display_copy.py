"""ORW-854 review: the browser-safe copy of a moveTo result keeps `moveRefused`, so the loop's refusal check still sees a refused move after the event output is swapped for the display copy."""
import json

from src import agent_loop as al


def test_a_refused_move_survives_the_display_copy_and_is_still_refused():
    raw = json.dumps({"moveRefused": "diary-room-not-asked", "note": "internal text that must not ride along"})
    shown = al._browser_tool_output("moveTo", {"output": raw})
    assert shown is not None and json.loads(shown).get("moveRefused") == "diary-room-not-asked"
    assert al._move_refused({"tool": "moveTo", "output": shown}) is True
    assert al._landed_tool_events([{"tool": "moveTo", "output": shown, "exit_code": 0}]) == []
