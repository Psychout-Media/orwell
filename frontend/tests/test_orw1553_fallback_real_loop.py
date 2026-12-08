"""ORW-1553: a turn whose reading fell back keeps the storyteller's tools, so what the player does still happens.
Real engine + the real FE turn route + the scripted stub as the model; the stub answers the reading call with no tool call (a fallback). Roles only."""
from __future__ import annotations

import json
import pathlib

import pytest

from test_m0_3_midgen_join import STUB, _post_form
from test_orw1290_reading_real_loop import _ENGINE_HAS_SETTLE, _engine, _new_game, stack_rd  # noqa: F401 (the module-scoped stack, reading on)
from _ws_turn_driver import ws_turn

pytestmark = [pytest.mark.browser, pytest.mark.skipif(not _ENGINE_HAS_SETTLE, reason="needs the world-first engine (settleWorld)")]


def _free_room(stack):
    """Play on until the house lets the player walk about, then return a room that is not the one they are in."""
    for _ in range(40):
        here = _engine(stack, "whereabouts").get("room")
        for room in ("kitchen", "backyard", "living-room"):
            if room == here:
                continue
            _engine(stack, "moveTo", {"room": room})
            if _engine(stack, "whereabouts").get("room") == room:
                _engine(stack, "moveTo", {"room": here})
                assert _engine(stack, "whereabouts").get("room") == here
                return room
        _engine(stack, "advanceGame")
    raise AssertionError("the house never let the player walk")


def test_after_a_failed_reading_the_storytellers_move_is_committed(stack_rd):  # noqa: F811
    _new_game(stack_rd)
    sid = _post_form(stack_rd["fe"], "/api/session", {"name": "rd1553", "model": "stub-narrator", "skip_validation": "true", "endpoint_id": stack_rd["endpoint_id"]}, headers=stack_rd["auth"]).get("id")
    assert sid
    room = _free_room(stack_rd)
    STUB.script.clear()
    STUB.forced_script.clear()
    STUB.reading_script.clear()  # no scripted reading: the call comes back with no proposals, a fallback
    STUB.script.append({"tool_calls": [{"name": "moveTo", "args": {"room": room}}]})
    STUB.script.append({"deltas": ["You are there."], "delay": 0})
    before = len(STUB.requests)
    res = ws_turn(stack_rd["fe"], sid, "Off I wander.", timeout=120, client_msg_id="rd1553-0", headers=stack_rd["auth"])
    assert res["done"] and res["saved"], res
    assert "[reading] outcome=fallback" in pathlib.Path(stack_rd["fe_log"]).read_text(errors="replace"), "the reading must really have failed"
    offered = [json.dumps(q.get("tools") or []) for q in STUB.requests[before:] if q.get("stream")]
    assert offered and '"moveTo"' in offered[0], "the storyteller was not offered moveTo after a failed reading"
    assert _engine(stack_rd, "whereabouts").get("room") == room
