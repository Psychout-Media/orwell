"""ORW-721 - a slow first connect is announced, and a refused one is retried in the background until the game is back.

Two player-facing behaviours of the live connection (the game build's only transport):
1. The first connect has not opened after about 3 s (a busy server): the player sees one quiet line ("I'm still connecting you ...") instead of silence, and it clears when the socket opens.
2. The connection is refused (the blocked-network notice shows). The page keeps trying in the background (2 s, 5 s, 10 s, 20 s, +-20%). When a try gets through the page is back on the live
   socket WITHOUT a reload, the notice is gone, and a line the player had queued goes out exactly once (never twice, never back into the message box).
The server's behaviour is played by a page-side shim around `WebSocket` for the game socket only: each connect attempt takes the next entry of a plan ({delay_ms} to open late, {refuse} to be
refused at once), so no timing depends on the machine. Real engine + real FE + the scripted stub + a real Chromium. Roles only.
"""
from __future__ import annotations

import json

import pytest

from test_m0_3_midgen_join import STUB, _stack  # noqa: F401  (the shared real-stack fixture)
from test_orw191_golden_flows import USER_BUBBLE, _launch, _open, _send, _wait_settled
from test_p0h_day1_clock_e2e import _session

pytestmark = pytest.mark.browser

_HAS = "([sel, t]) => Array.from(document.querySelectorAll(sel)).some(e => (e.textContent||'').includes(t))"

# Wraps WebSocket for the game socket only. Each new connect shifts the next entry off window.__wsPlan (default: open at once).
_SHIM = r"""
(() => {
  const Real = window.WebSocket;
  window.__wsPlan = %PLAN%;
  window.__wsAttempts = [];
  window.__orw721Notes = [];
  window.__orw721Events = [];
  window.WebSocket = function (url, protocols) {
    if (!String(url).includes('/api/ws/session')) return protocols === undefined ? new Real(url) : new Real(url, protocols);
    const plan = window.__wsPlan.length ? window.__wsPlan.shift() : {};
    window.__wsAttempts.push({ at: Math.round(performance.now()), plan });
    const self = this;
    self.url = url; self.readyState = 0; self.protocol = ''; self.extensions = ''; self.bufferedAmount = 0; self.binaryType = 'blob';
    self.onopen = self.onmessage = self.onclose = self.onerror = null;
    let real = null, dead = false;
    const fire = (name, ev) => { try { if (typeof self[name] === 'function') self[name](ev); } catch (e) { console.error(e); } };
    const go = () => {
      if (dead) return;
      if (plan.refuse) { self.readyState = 3; fire('onerror', {}); fire('onclose', { code: 1006 }); return; }
      real = new Real(url);
      real.onopen = (e) => { if (dead) return; self.readyState = 1; fire('onopen', e); };
      real.onmessage = (e) => { if (!dead) fire('onmessage', e); };
      real.onerror = (e) => { if (!dead) fire('onerror', e); };
      real.onclose = (e) => { if (dead) return; self.readyState = 3; fire('onclose', e); };
    };
    setTimeout(go, plan.delay_ms || 0);
    self.send = (d) => { if (real && real.readyState === 1) real.send(d); else throw new Error('not open'); };
    self.close = () => { dead = true; self.readyState = 3; try { if (real) real.close(); } catch (_) {} };
  };
  Object.assign(window.WebSocket, { CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3 });
  const seen = (n) => { if (!window.__orw721Notes.includes(n)) window.__orw721Notes.push(n); };
  setInterval(() => {
    if (!document.body) return;
    const t = document.body.innerText || '';
    if (t.includes("still connecting you")) seen('connecting');
    if (t.includes('blocks the live connection') || t.includes('did not answer the live connection')) seen('blocked');
  }, 20);
  ['orwell:ws-slow', 'orwell:ws-blocked', 'orwell:ws-active'].forEach((n) => window.addEventListener(n, () => window.__orw721Events.push(n + '@' + Math.round(performance.now()))));
  window.__orw721Marker = 'same-page';
})();
"""


def _ctx(browser, plan):
    ctx = browser.new_context()
    ctx.add_init_script(_SHIM.replace("%PLAN%", json.dumps(plan)))
    return ctx


def test_a_first_connect_that_is_slow_says_so_and_clears_when_it_opens(_stack):  # noqa: F811
    from playwright.sync_api import sync_playwright

    _session(_stack, "orw721-slow-connect-notice")
    with sync_playwright() as pw:
        browser = _launch(pw)
        ctx = _ctx(browser, [{"delay_ms": 6000}])  # the first connect opens about 6 s late
        page = _open(browser, _stack, ctx)
        # it opens (about 6 s after the connect began): the page is live and the line is gone. Waiting on the real event, not a clock: the notice must have been announced BEFORE the socket opened.
        page.wait_for_function("() => window.OrwellWs.mode() === 'ws' && window.OrwellWs.isActive()", timeout=60000)
        events = page.evaluate("() => window.__orw721Events")
        slow = [e for e in events if e.startswith("orwell:ws-slow")]
        active = [e for e in events if e.startswith("orwell:ws-active")]
        assert len(slow) == 1, f"the slow-connect notice is announced once: {events}"
        assert int(slow[0].split("@")[1]) < int(active[0].split("@")[1]), f"the notice came before the socket opened: {events}"
        assert page.evaluate("() => window.__orw721Notes.includes('connecting')"), "the player saw the 'still connecting' line"
        page.wait_for_function("() => !(document.body.innerText || '').includes('still connecting you')", timeout=8000)
        notes = page.evaluate("() => window.__orw721Notes")
        assert "blocked" not in notes, f"a slow connect was taken for a blocked network: {notes}"
        browser.close()


def test_a_refused_connection_is_retried_in_the_background_and_a_queued_line_goes_out_once(_stack):  # noqa: F811
    from playwright.sync_api import sync_playwright

    _session(_stack, "orw721-background-recovery")
    STUB.script.clear()
    say, reply = "Recovery line: queued while the connection is refused.", "The queued line lands once, recovery-one."
    with sync_playwright() as pw:
        browser = _launch(pw)
        ctx = _ctx(browser, [{"refuse": True}, {"refuse": True}, {"refuse": True}])  # the first three connects are refused, the fourth gets through
        page = _open(browser, _stack, ctx)
        # the first connect is refused: the player is told (the blocked-network notice), the page is in fallback
        page.wait_for_function("() => window.__orw721Notes.includes('blocked')", timeout=15000)
        assert page.evaluate("() => window.OrwellWs.mode()") in ("fallback", "idle", "negotiating")
        # a line sent while the connection is down is queued, and must not reach the narrator yet
        STUB.script.append({"deltas": [reply], "delay": 0})
        n_before = len(STUB.script)
        ctx.set_offline(True)
        _send(page, say)
        page.wait_for_function(_HAS, arg=[USER_BUBBLE, say], timeout=10000)
        assert len(STUB.script) == n_before, "nothing is delivered while the connection is down"
        ctx.set_offline(False)
        # background tries (2 s, 5 s, ...) run; the fourth connect gets through with no reload
        page.wait_for_function("() => window.OrwellWs.mode() === 'ws' && window.OrwellWs.isActive()", timeout=90000)
        assert page.evaluate("() => window.__orw721Marker") == "same-page", "the page was reloaded"
        attempts = page.evaluate("() => window.__wsAttempts")
        assert len(attempts) >= 4, f"expected the refused tries and then the one that got through: {attempts}"
        # the queued line is delivered once, and the reply settles
        _wait_settled(page, reply)
        sent = [r for r in list(STUB.requests) if r.get("stream") and r.get("tools") and say in json.dumps((r.get("messages") or [])[-2:])]
        assert len(sent) == 1, f"the queued line reached the narrator {len(sent)} times, not once"
        assert page.input_value("#message") == "", "the line did not come back into the message box"
        page.wait_for_function("() => !(document.body.innerText || '').includes('blocks the live connection')", timeout=10000)
        assert page.evaluate("() => document.querySelectorAll('#chat-history .msg.msg-user').length && Array.from(document.querySelectorAll('#chat-history .msg.msg-user')).filter(e => (e.textContent||'').includes('Recovery line')).length") == 1
        browser.close()
