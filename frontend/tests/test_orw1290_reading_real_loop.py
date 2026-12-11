"""ORW-1290 (TC-3.2) criterion 2, the real loop: the reading call reads a move, the engine REFUSES it (the opening champagne toast pins the player with the house), and the narrator is told it was blocked.
Real engine + the real FE turn route + the scripted stub as the model, with ORWELL_WORLD_FIRST and ORWELL_READING_CALL on. Roles only; no player text of value. Needs the built engine bundle."""
from __future__ import annotations

import json
import os
import pathlib
import uuid

import pytest

import test_m0_3_midgen_join as m03
from test_m0_3_midgen_join import STUB
from test_m0_3_midgen_join import _post_form, _post_json
from _ws_turn_driver import ws_turn

_REPO = pathlib.Path(__file__).resolve().parents[2]
_ENGINE_HAS_SETTLE = any('name: "settleWorld"' in p.read_text(errors="replace") for p in [_REPO / "src" / "surfaces" / "tools" / "registry.ts"] if p.exists())

pytestmark = [pytest.mark.browser, pytest.mark.skipif(not _ENGINE_HAS_SETTLE, reason="needs the world-first engine (settleWorld)")]


@pytest.fixture(scope="module")
def stack_rd():
    prior = {k: os.environ.get(k) for k in ("ORWELL_WORLD_FIRST", "ORWELL_READING_CALL")}
    os.environ["ORWELL_WORLD_FIRST"] = "1"
    os.environ["ORWELL_READING_CALL"] = "1"
    try:
        yield from m03._boot_stack(auth_user="rd1290")
    finally:
        for k, v in prior.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _engine(stack, name, args=None):
    r = _post_json(stack["engine"], "/player/call", {"name": name, "args": args or {}}, headers={"X-Orwell-User": "rd1290"})
    assert "result" in r, f"{name} -> {r}"
    return r["result"]


def _new_game(stack):
    """Each test starts its own game: CI may give the two tests of this file to different workers, so neither can lean on the other having run."""
    r = _post_json(stack["fe"], "/api/orwell/new-game", {"playerName": "P", "confirm": True, "seed": 1}, timeout=120, headers=stack["auth"])
    assert r.get("started"), r


def test_a_refused_move_is_committed_once_refused_by_the_engine_and_told_to_the_narrator(stack_rd):
    _new_game(stack_rd)
    sid = _post_form(stack_rd["fe"], "/api/session", {"name": "rd1290", "model": "stub-narrator", "skip_validation": "true", "endpoint_id": stack_rd["endpoint_id"]}, headers=stack_rd["auth"]).get("id")
    assert sid
    before = _engine(stack_rd, "whereabouts").get("room")
    STUB.script.clear()
    STUB.forced_script.clear()
    STUB.reading_script.clear()
    STUB.reading_script.append({"proposals": [{"kind": "move", "targets": {"ids": [], "room": "bedroom-a"}, "words": "go to the bedroom", "pressed": []}]})
    STUB.script.append({"deltas": ["The house stays together for the toast."], "delay": 0})
    req_before = len(STUB.requests)
    res = ws_turn(stack_rd["fe"], sid, "Let's go to the bedroom.", timeout=120, client_msg_id="rd1290-0", headers=stack_rd["auth"])
    assert res["done"] and res["saved"], res
    # the engine refused (ORW-1524: the bedrooms are locked until the champagne circle closes): the player is where they were
    assert _engine(stack_rd, "whereabouts").get("room") == before
    # the reading owned the message and the narrator was told the move was blocked, exactly once
    log = pathlib.Path(stack_rd["fe_log"]).read_text(errors="replace")
    assert log.count("[reading-dispose] acts=['moveTo']") == 1, "the reading must dispose the move exactly once"
    narrator = [json.dumps(q) for q in STUB.requests[req_before:] if q.get("stream")]
    assert narrator and any("did NOT get into the bedroom a" in q for q in narrator), "the narrator was not told the move was refused"


def test_a_wait_in_words_no_gate_knows_reaches_the_engines_hang_out_through_the_real_turn(stack_rd):
    """ORW-1300: the reading's typed wait is carried from the pre-narrator slot to the framing of the same turn; the engine decides (a pass of time or a refusal) and the narrator is told which."""
    _new_game(stack_rd)
    sid = _post_form(stack_rd["fe"], "/api/session", {"name": "rd1300", "model": "stub-narrator", "skip_validation": "true", "endpoint_id": stack_rd["endpoint_id"]}, headers=stack_rd["auth"]).get("id")
    assert sid
    STUB.script.clear()
    STUB.forced_script.clear()
    STUB.reading_script.clear()
    STUB.reading_script.append({"proposals": [{"kind": "other", "words": "let the day drift by", "wait": {"passesTime": True, "minutes": 60}}]})
    STUB.script.append({"deltas": ["The room carries on."], "delay": 0})
    req_before = len(STUB.requests)
    try:  # a fresh message id per attempt: with a fixed one a rerun is taken as a retry, which passes no second wait, so it could never go green
        res = ws_turn(stack_rd["fe"], sid, "I'll let the day drift by.", timeout=120, client_msg_id=f"rd1300-{uuid.uuid4().hex[:8]}", headers=stack_rd["auth"])
    except Exception as e:  # a stalled turn says where it stood, and leaves nothing scripted for the next test on this stack
        STUB.script.clear()
        STUB.reading_script.clear()
        raise AssertionError("the wait turn did not finish: " + type(e).__name__ + "\n" + "\n".join(pathlib.Path(stack_rd["fe_log"]).read_text(errors="replace").splitlines()[-60:])) from e
    assert res["done"] and res["saved"], res
    narrator = [json.dumps(q) for q in STUB.requests[req_before:] if q.get("stream")]
    log = pathlib.Path(stack_rd["fe_log"]).read_text(errors="replace").splitlines()
    why = [ln[:220] for ln in log if any(k in ln for k in ("[reading", "tool_choice", "forced", "WAIT", "hang"))][-30:]
    status = _engine(stack_rd, "gameStatus")
    assert narrator and any(("WAIT NOT TAKEN" in q) or ("HANG OUT (engine-decided" in q) for q in narrator), (
        f"the narrator was told nothing about the wait; unread reading script={len(STUB.reading_script)} narrator requests={len(narrator)} "
        f"pending={(status or {}).get('pending')} phase={(status or {}).get('phase')}\n" + "\n".join(why))


def test_orw1289_crit3_one_reading_request_per_turn_and_it_comes_before_the_story(stack_rd):
    """ORW-1289 (TC-3.1) criterion 3, the real loop: one turn makes exactly ONE reading request (the forced proposal tool, temperature 0), and it is sent before the narrator's streamed prose request."""
    from src import reading_call as rc
    _new_game(stack_rd)
    sid = _post_form(stack_rd["fe"], "/api/session", {"name": "rd1289c3", "model": "stub-narrator", "skip_validation": "true", "endpoint_id": stack_rd["endpoint_id"]}, headers=stack_rd["auth"]).get("id")
    assert sid
    STUB.script.clear()
    STUB.forced_script.clear()
    STUB.reading_script.clear()
    STUB.reading_script.append({"proposals": [{"kind": "talk", "targets": {"ids": [], "room": None}, "words": "good to be here", "pressed": []}]})
    STUB.script.append({"deltas": ["The room hums along."], "delay": 0})
    req_before = len(STUB.requests)
    res = ws_turn(stack_rd["fe"], sid, "Good to be here, everyone.", timeout=120, client_msg_id="rd1289c3-0", headers=stack_rd["auth"])
    assert res["done"] and res["saved"], res

    def is_reading(q):
        tc = q.get("tool_choice")
        return isinstance(tc, dict) and (tc.get("function") or {}).get("name") == rc.TOOL_NAME

    said = "Good to be here, everyone."
    new = [q for q in STUB.requests[req_before:] if said in json.dumps(q)]  # only the requests that carry THIS turn's message: a background request from the new game's opening is not this turn's
    reads = [i for i, q in enumerate(new) if is_reading(q)]
    prose = [i for i, q in enumerate(new) if q.get("stream") and not is_reading(q)]
    assert len(reads) == 1, f"one reading request per turn, saw {len(reads)}"
    assert prose, "the narrator's prose request was made"
    assert reads[0] < prose[0], "the reading request is sent before the prose request"
    assert new[reads[0]].get("temperature") == 0.0
