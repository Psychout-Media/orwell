"""ORW-775 part 3: the header after a ceremony the NARRATOR runs inside the turn.

The ORW-740a walk drives ceremonies engine-direct and types plain chat into the page. Here the scripted fake narrator itself calls the ceremony tool (`submitDecision`, answering the staged
competition card) in the middle of the reply, which is the path where the tool-result seam (`orwellGameChanged`) must refresh the House panel. After that reply the bubble's stamp and the
panel's week / phase / time-of-day rows must equal what the engine's own public state says (through the production stamp function), the same string in both places, with no reload.
Real engine + real FE + a real Chromium page; invented names only (none appear). The 740a walk and its waits are untouched."""
from __future__ import annotations

import json
import time
import urllib.request

import pytest

from test_m0_3_midgen_join import STUB, _stack  # noqa: F401
from test_a40_due_ceremony_real_loop import _fresh
from test_p0h_day1_clock_e2e import _engine, _send, _session, _start_day
from test_orw191_golden_flows import COMPOSER
from _a64_decisions import answer_for

pytestmark = pytest.mark.browser


def test_the_header_agrees_after_the_narrator_answers_the_competition_card_inside_the_turn(_stack):  # noqa: F811
    from playwright.sync_api import sync_playwright
    from routes import chat_helpers as ch
    _fresh(_stack, 5)
    sid = _session(_stack, "orw775-walk")
    _start_day(_stack, sid)
    pending = None
    for i in range(1, 60):  # plain lines until the competition card is staged at its due hour
        _send(_stack, sid, f"Plain chat line {i}.", f"orw775-{i}")
        pending = (_engine(_stack, "getGameState").get("pending") or None)
        if pending:
            break
    assert pending and str(pending.get("kind", "")).startswith("comp-"), f"the walk never staged the competition card: {pending}"
    answer = answer_for(pending)

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.goto(_stack["fe"] + "/", wait_until="load")
        page.wait_for_function(f"() => {{ const m = document.querySelector('{COMPOSER}'); return !!m && !m.disabled; }}", timeout=20000)
        # the narrator answers the card itself, mid-reply, then voices a line
        STUB.script.append({"tool_calls": [{"name": "submitDecision", "args": answer}]})
        STUB.script.append({"deltas": ["The room goes quiet as the round starts."], "delay": 0})
        observed = {ch._format_game_moment(_engine(_stack, "getGameState"))}
        page.click(COMPOSER); page.fill(COMPOSER, "I am ready."); page.keyboard.press("Enter")
        settled_js = """(t) => { const all = Array.from(document.querySelectorAll('#chat-history .msg')).filter(e => e.style.display !== 'none');
            const i = all.findIndex(e => e.matches('.msg-user') && (e.textContent || '').includes(t));
            const last = all[all.length - 1];
            return i >= 0 && last && last.matches('.msg-ai') && all.indexOf(last) > i && !document.querySelector('#chat-history .msg-ai.streaming'); }"""
        t0 = time.time(); last_seq = None; still_since = None
        while True:
            gs = _engine(_stack, "getGameState")
            observed.add(ch._format_game_moment(gs))
            if gs.get("beatSeq") != last_seq:
                last_seq, still_since = gs.get("beatSeq"), time.time()
            if page.evaluate(settled_js, "I am ready.") and time.time() - still_since >= 2.0:
                break
            assert time.time() - t0 < 90, "the reply never settled"
            page.wait_for_timeout(400)
        assert not STUB.script, "the scripted ceremony tool call was never made (the test would prove nothing)"

        def _panel():
            return page.evaluate("() => [ (document.getElementById('os-week')||{}).textContent, (document.getElementById('os-phase')||{}).textContent, (document.getElementById('os-tod')||{}).textContent ].join(' | ')")

        expect = ch._format_game_moment(gs).split(" · ")
        end = time.time() + 12
        panel = _panel()
        while time.time() < end:  # the panel is event driven: it gets up to 12 s to catch up with the still engine
            p = [x.strip() for x in panel.split("|")]
            if len(p) == 3 and (p[0], p[1]) == (expect[0], expect[1]):
                break
            page.wait_for_timeout(500)
            gs = _engine(_stack, "getGameState"); expect = ch._format_game_moment(gs).split(" · "); panel = _panel()
        stamp = page.evaluate("() => { const e = Array.from(document.querySelectorAll('#chat-history .msg-ai .role-timestamp-moment')); return e.length ? e[e.length-1].textContent.trim() : null }")
        browser.close()
    p = [x.strip() for x in panel.split("|")]
    assert stamp in observed, ("the bubble stamp is not a moment of this turn", stamp, sorted(observed))
    assert len(p) == 3 and (p[0], p[1]) == (expect[0], expect[1].rsplit(" · ", 1)[0] if len(expect) == 4 else expect[1]), ("the panel header differs from the engine after the narrator's ceremony call", expect, panel)
