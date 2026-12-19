"""ORW-1306 (PR 3, source pins): a reply held until checked keeps its node through the settle.

The browser gate is test_orw1306_second_window_body_browser.py (two windows on the real stack). These pins hold the three seams it rides on:
  * chatWsSplice marks a round whose reply came as the ONE delta right behind `held_end` (`_heldWhole`), and at the end of the run keeps that bubble (never removes
    it first, even for a multi-round run) and flags it `_orwKeepOnSettle`;
  * chatReconcile's rebuild builds the saved row INTO a flagged bubble (`_intoEl`) when the row renders as exactly one bubble;
  * chatRenderer.addMessage (the one renderer, ADR 0015) builds into that element after emptying it, else into a new one.
"""
from __future__ import annotations

import os
import re

JS = os.path.join(os.path.dirname(__file__), "..", "static", "js")


def _src(name):
    with open(os.path.join(JS, name), encoding="utf-8") as fh:
        return fh.read()


def test_the_splice_marks_only_the_one_delta_behind_held_end():
    s = _src("chatWsSplice.js")
    assert "if (d.type === 'held_end') { _wsCancelPendingWriting(); _onWsChatFrame._afterHeldEnd = true; return; }" in s, "held_end must arm the 'next delta is the whole reply' flag"
    assert re.search(r"const afterHeldEnd = !!_onWsChatFrame._afterHeldEnd;\s*_onWsChatFrame._afterHeldEnd = false;", s), "the flag must last exactly one frame"
    assert "round._heldWhole = afterHeldEnd && round._replyDeltas === 1" in s, "only the round's single reply delta, right behind held_end, is a whole reply"
    assert "if (!d.thinking) { round._replyDeltas" in s, "reasoning deltas never count as the reply (the channel split)"


def test_the_settle_keeps_a_whole_reply_and_still_discards_other_rich_holders():
    s = _src("chatWsSplice.js")
    done = s[s.index("if (d.done) {"):]
    assert "round._heldWhole && round.holder.dataset && round.holder.dataset.dbId" in done, "a kept bubble needs its saved row id (message_saved)"
    assert "round.holder._orwKeepOnSettle = true" in done
    assert "if (rich && round && round.holder && !keepWhole) { try { round.holder.remove(); }" in done, "other rich holders are discarded as before"
    assert done.index("_orwKeepOnSettle = true") < done.index("_softReloadHistory(sid)"), "the flag must be set before the settle reconcile runs"


def test_the_reconcile_builds_into_the_kept_bubble_only_for_a_one_bubble_row():
    s = _src("chatReconcile.js")
    rebuild = s[s.index("const _keepById = new Map();"):s.index("for (const el of _pendingToPreserve)")]
    assert "el._orwKeepOnSettle && el.dataset.dbId" in rebuild
    assert "el._orwKeepOnSettle = false" in rebuild, "the flag is consumed once"
    assert "_expectedVisibleBubbleCount([msg]) === 1) meta._intoEl = _keepEl" in rebuild, "a row split into several text bubbles is rebuilt as before"
    assert rebuild.index("_keepById.set") < rebuild.index("box.innerHTML = ''"), "the kept bubbles are collected before the transcript is cleared"


def test_the_one_renderer_builds_into_the_given_element_after_emptying_it():
    s = _src("chatRenderer.js")
    helper = s[s.index("function _bubbleEl(metadata)"):s.index("export function addMessage(")]
    assert "metadata._intoEl = null" in helper, "taken once: later bubbles of the message are new"
    assert "el.removeAttribute(a.name)" in helper and "el.replaceChildren()" in helper, "the element is emptied so the build equals a new element's"
    assert s.count("_bubbleEl(metadata)") == 3, "the single-bubble path and the multi-round text bubble both build through it (plus its definition)"
