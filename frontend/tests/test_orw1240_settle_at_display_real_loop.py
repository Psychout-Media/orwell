"""ORW-1240 (TC-5.7), acceptance line 1: the REAL loop. Real engine (dist/main.js) + the real FE turn route over the socket + a scripted OpenAI-compatible stub as the fake model.

One shown turn where the player talks with a houseguest in the room: the narrator's reply names them, the scene belt's extraction (the stub's answer) proposes the scene, and the belt
STAGES the fold. Then NO further message is sent. The scene's consequence must reach the engine once the settle window ends (a short window set for the stack), or at once when the
player leaves. On the old code (or with ORWELL_SETTLE_AT_DISPLAY=0) it waits for the next message and this fails. Roles only; no player text.
Needs the built engine bundle (`npm run build`; skips cleanly without it)."""
from __future__ import annotations

import json
import os
import pathlib
import time

import pytest

import test_m0_3_midgen_join as m03
from test_m0_3_midgen_join import STUB, _post_json
from test_p0h_day1_clock_e2e import _session
from _ws_turn_driver import ws_turn

pytestmark = pytest.mark.browser

_SETTLED = "settled deferred scene fold"


def _boot(window_s: str):
    prior = {k: os.environ.get(k) for k in ("ORWELL_SETTLE_AT_DISPLAY_DELAY_S", "ORWELL_SETTLE_AT_DISPLAY")}
    os.environ["ORWELL_SETTLE_AT_DISPLAY_DELAY_S"] = window_s  # the FE subprocess inherits it
    os.environ.pop("ORWELL_SETTLE_AT_DISPLAY", None)  # the setting's own default (on)
    try:
        yield from m03._boot_stack()
    finally:
        for k, v in prior.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


@pytest.fixture
def stack_short():
    yield from _boot("2")


@pytest.fixture
def stack_long():
    yield from _boot("600")  # far longer than the test waits: only the player leaving can settle it in time


def _engine(stack, name, args=None):
    r = _post_json(stack["engine"], "/player/call", {"name": name, "args": args or {}})
    assert "result" in r, f"{name} -> {r}"
    return r["result"]


def _log(stack):
    return pathlib.Path(stack["fe_log"]).read_text(errors="replace")


def _someone_here(stack):
    """A houseguest in the player's room (the engine's own presence read), as (id, name)."""
    wa = _engine(stack, "whereabouts")
    for p in wa.get("present") or []:
        if isinstance(p, dict) and p.get("id") and p.get("name") and not p.get("isPlayer"):
            return p["id"], p["name"]
    pytest.skip(f"no houseguest is in the player's room at this seed: {json.dumps(wa)[:300]}")


def _script_scene(hg_id, hg_name):
    """The narrator voices a real exchange with the houseguest; the scene extraction (a non-streaming helper call carrying the roster) proposes that scene."""
    STUB.script.clear()
    STUB.forced_script.clear()
    STUB.script.append({"deltas": [f"{hg_name} pulls up a stool next to you at the counter and listens closely. ",
                                   f"\"I like that you came straight to me,\" {hg_name} says, and the two of you talk quietly for a long while about the week ahead. "],
                        "delay": 0})
    scene = {"withIds": [hg_id], "kind": "bonding", "content": f"The player and {hg_id} talked quietly at the counter about the week ahead."}

    def answer(req):
        body = json.dumps(req.get("messages") or [])
        return json.dumps(scene) if "ROSTER (id = name)" in body else None
    STUB.utility_answer = answer


def _one_shown_turn(stack, tag):
    sid = _session(stack, tag)
    hg_id, hg_name = _someone_here(stack)
    _script_scene(hg_id, hg_name)
    log_before = len(_log(stack))
    res = ws_turn(stack["fe"], sid, "I sit down next to them and ask how they are holding up.", timeout=120, client_msg_id=f"{tag}-1")
    assert res["done"] and res["saved"], "the turn never completed with a saved reply"
    return log_before


def _wait_for(stack, log_before, needle, budget):
    deadline = time.time() + budget
    while time.time() < deadline:
        if needle in _log(stack)[log_before:]:
            return True
        time.sleep(0.25)
    return False


def test_a_shown_scene_settles_when_its_window_ends_without_a_next_message(stack_short):
    try:
        log_before = _one_shown_turn(stack_short, "o1240w")
        turn_log = _log(stack_short)[log_before:]
        assert "staged scene fold for deferred settle" in turn_log, "the scene belt staged no fold on the shown turn: " + turn_log[-2000:]
        assert _wait_for(stack_short, log_before, _SETTLED, 20), \
            "the shown scene's consequence never reached the engine without a next message: " + _log(stack_short)[log_before:][-3000:]
        tail = _log(stack_short)[log_before:]
        assert tail.index("staged scene fold for deferred settle") < tail.index(_SETTLED)
        assert tail.count(_SETTLED) == 1, "the scene settles once"
    finally:
        STUB.utility_answer = None


def test_a_shown_scene_settles_promptly_when_the_player_leaves(stack_long):
    """The window is 600 s. The turn's socket closes when the turn is done (the driver's connection ends): that was the chat's only socket, so
    after the short leave grace the player has left and the shown scene settles at once, without the window or a next message."""
    try:
        log_before = _one_shown_turn(stack_long, "o1240l")
        left_at = time.time()
        assert "staged scene fold for deferred settle" in _log(stack_long)[log_before:], "the scene belt staged no fold on the shown turn"
        assert _wait_for(stack_long, log_before, _SETTLED, 20), \
            "the player left but the shown scene's consequence did not reach the engine: " + _log(stack_long)[log_before:][-3000:]
        assert time.time() - left_at < 20, "settled promptly, not at the end of the window"
        time.sleep(2)
        assert _log(stack_long)[log_before:].count(_SETTLED) == 1, "the scene settles once"
    finally:
        STUB.utility_answer = None
