"""A40, the narrator-called half of `test_a40_due_ceremony_real_loop.py`, on its own stack with the reading call OFF.

ORW-1300: with the reading on, the narrator no longer holds `advanceGame`, so a scripted call proves nothing. The reading-off path is the rollback, and there the hold must still work.
"""
from __future__ import annotations

import os

import pytest

from test_a40_due_ceremony_real_loop import _board, _fresh
from test_m0_3_midgen_join import STUB, _stack  # noqa: F401  (the shared real-stack fixture)
from test_p0h_day1_clock_e2e import _send, _session, _start_day

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module", autouse=True)
def _reading_call_off():
    """Set before the module's stack boots: the front end is a separate process and takes its environment then."""
    was = os.environ.get("ORWELL_READING_CALL")
    os.environ["ORWELL_READING_CALL"] = "0"
    yield
    if was is None:
        os.environ.pop("ORWELL_READING_CALL", None)
    else:
        os.environ["ORWELL_READING_CALL"] = was


def test_a_narrator_that_calls_advance_early_does_not_start_the_competition(_stack):  # noqa: F811
    """The model-driven path: the player asks early and the fake narrator DOES call advanceGame (a real model often will). The FE's production hold must not let the competition start before it is due."""
    _fresh(_stack)
    sid = _session(_stack, "a40-adv")
    _start_day(_stack, sid)
    before, pending_before, _, _ = _board(_stack)
    STUB.script.append({"tool_calls": [{"name": "advanceGame", "args": {}}]})
    STUB.script.append({"deltas": ["Alright, the house heads out to the backyard."], "delay": 0})
    body = _send(_stack, sid, "Let's start the Head of Household competition right now.", "a40-adv-1")
    assert "advanceGame" in body and not STUB.script, "the scripted advanceGame call must actually have been made (otherwise this proves nothing)"
    after, pending, hoh, phase = _board(_stack)
    assert after["due"] is False
    assert pending is None, f"a model-called advanceGame at 8am staged a card ({pending}) - production owns the schedule"
    assert hoh is None and phase in ("premiere", "hoh-competition")
