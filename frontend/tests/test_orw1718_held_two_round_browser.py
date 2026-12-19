"""ORW-1718 (browser gate): a held reply with prose in two tool rounds stays ONE bubble through the settle, in every window.

The hold (ORW-1235) delivers the reply as one block; before this change the turn's row kept one round text per tool round, so the end-of-run settle (and any
reload) painted one bubble per round: the layout changed after the player had read the reply. Now the row stores the reply as delivered.

Real engine + real FE + the scripted stub + a real Chromium, with the ORW-1306 PR 3 harness: round one writes two sentences and calls a tool, round two writes two
sentences behind the gate (the loop passes a sentence into the hold once the next one has started). Roles only; the reply text is a tag.
"""
from __future__ import annotations

import threading

import pytest

from test_m0_3_midgen_join import (  # noqa: F401  (the shared real-stack fixture + the per-test fresh stub queue)
    _stack, _fresh_stub_script, _canon, _set_hold, _type_send, _wait_stub_took, STUB,
)
from test_orw1306_second_window_body_browser import _ctx, _open, _launch, _settle, _fresh, _assert_kept

pytestmark = pytest.mark.browser


def _script(tag, gate):
    STUB.script.append({"deltas": [f"{tag}-00 the hall goes quiet. ", f"{tag}-02 a light goes out. "], "delay": 0, "tool_calls": [{"name": "whereabouts", "args": {}}]})
    entry = {"deltas": [f"{tag}-03 footsteps on the stairs. ", f"{tag}-01 a door clicks shut."], "delay": 0, "gate": gate}
    STUB.script.append(entry)
    return entry


@pytest.mark.flaky(reruns=0)
def test_a_held_two_round_reply_is_one_bubble_in_every_window_and_after_reload(_stack):
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    canon = _canon(_stack)
    gate = threading.Event()
    tag = "tworound"
    try:
        with sync_playwright() as pw:
            browser = _launch(pw)
            a = _open(_ctx(browser), fbase, canon, tag)
            b = _open(_ctx(browser), fbase, canon, tag)   # a second window on the same game, watching
            entry = _script(tag, gate)
            _type_send(a, "Wait in the hall and listen.")
            _wait_stub_took(entry)
            for p in (a, b):
                assert not p.evaluate("(t) => (document.getElementById('chat-history').textContent || '').includes(t)", tag), "part of the held reply was shown"
            gate.set()
            sa, sb = _settle(a, tag), _settle(b, tag)
            for st, who in ((sa, "sending window"), (sb, "second window")):
                _assert_kept(st, who, tag)
                for part in ("-02", "-03"):
                    assert f"{tag}{part}" in st["body"], f"{who}: the first round's prose is not in the one bubble: {st['body']!r}"
            assert sa["db"] and sa["db"] == sb["db"] and sa["body"] == sb["body"], f"the windows ended on different replies: A={sa['body']!r} B={sb['body']!r}"
            fresh = _fresh(browser, fbase, canon, tag)
            assert fresh["n"] == 1 and fresh["db"] == sa["db"], f"a fresh window paints {fresh['n']} bubbles for the reply: {fresh['body']!r}"
            assert sa["html"] == fresh["html"] and sb["html"] == fresh["html"], (
                f"the kept bubble differs from what a reload renders:\nA:     {sa['html']}\nB:     {sb['html']}\nfresh: {fresh['html']}")
            b.reload(wait_until="load", timeout=30000)
            b.wait_for_function("(id) => window.sessionModule && window.sessionModule.getCurrentSessionId() === id", arg=canon, timeout=30000)
            b.evaluate("(t) => { window.__rb.tag = t; window.__rb.full = t + '-01'; }", tag)
            sr = _settle(b, tag)
            assert sr["n"] == 1 and sr["db"] == sa["db"] and sr["html"] == fresh["html"], f"the reloaded window paints {sr['n']} bubbles: {sr['body']!r}"
            browser.close()
    finally:
        gate.set()
