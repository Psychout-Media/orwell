"""ORW-1711 - a line queued while the live connection is down survives an outage longer than its retries and goes out exactly once when the socket returns.

The player sends a line while offline. The link comes back, but the game socket stays refused for about a minute (a server restart that runs long), then the server is back. Each outbox retry
asked the socket for a recovery attempt and each refused attempt spent one of the line's four retries, so after about 45 s the line was marked "Not delivered" and left the queue: the
`orwell:ws-active` flush had nothing to send. Now a refusal that is only "the socket is not up" does not spend a retry while the page is still recovering the socket in the background: the line
stays queued, reaches the narrator exactly once after `orwell:ws-active`, and the attempts stay bounded (no reconnect storm).
The server's behaviour is played by a page-side shim around `WebSocket` for the game socket only (window.__wsMode decides each new connect: 'ok' or 'refuse'). Real engine + real FE + the
scripted stub + a real Chromium. Roles only.
"""
from __future__ import annotations

import json
import time

import pytest

from test_m0_3_midgen_join import STUB, _stack  # noqa: F401  (the shared real-stack fixture)
from test_orw191_golden_flows import USER_BUBBLE, _launch, _open, _send, _wait_settled
from test_p0h_day1_clock_e2e import _session

pytestmark = pytest.mark.browser

_HAS = "([sel, t]) => Array.from(document.querySelectorAll(sel)).some(e => (e.textContent||'').includes(t))"

_SHIM = r"""
(() => {
  const Real = window.WebSocket;
  window.__wsMode = 'refuse';
  window.__wsAttempts = [];
  window.WebSocket = function (url, protocols) {
    if (!String(url).includes('/api/ws/session')) return protocols === undefined ? new Real(url) : new Real(url, protocols);
    const mode = window.__wsMode;
    window.__wsAttempts.push({ at: Math.round(performance.now()), mode });
    const self = this;
    self.url = url; self.readyState = 0; self.protocol = ''; self.extensions = ''; self.bufferedAmount = 0; self.binaryType = 'blob';
    self.onopen = self.onmessage = self.onclose = self.onerror = null;
    let real = null, dead = false;
    const fire = (name, ev) => { try { if (typeof self[name] === 'function') self[name](ev); } catch (e) { console.error(e); } };
    setTimeout(() => {
      if (dead) return;
      if (mode === 'refuse') { self.readyState = 3; fire('onerror', {}); fire('onclose', { code: 1006 }); return; }
      real = new Real(url);
      real.onopen = (e) => { if (dead) return; self.readyState = 1; fire('onopen', e); };
      real.onmessage = (e) => { if (!dead) fire('onmessage', e); };
      real.onerror = (e) => { if (!dead) fire('onerror', e); };
      real.onclose = (e) => { if (dead) return; self.readyState = 3; fire('onclose', e); };
    }, 0);
    self.send = (d) => { if (real && real.readyState === 1) real.send(d); else throw new Error('not open'); };
    self.close = () => { dead = true; self.readyState = 3; try { if (real) real.close(); } catch (_) {} };
  };
  Object.assign(window.WebSocket, { CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3 });
})();
"""


def _sent(say):
    return [r for r in list(STUB.requests) if r.get("stream") and r.get("tools") and say in json.dumps((r.get("messages") or [])[-2:])]


def test_a_line_queued_through_a_long_outage_goes_out_once_when_the_socket_returns(_stack):  # noqa: F811
    from playwright.sync_api import sync_playwright

    _session(_stack, "orw1711-long-outage")
    STUB.script.clear()
    say, reply = "Outage line: queued while the game socket is refused for a minute.", "The outage line lands once, outage-one."
    with sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context()
        ctx.add_init_script(_SHIM)
        page = _open(browser, _stack, ctx)
        page.wait_for_function("() => window.OrwellWs.mode() === 'fallback'", timeout=20000)
        STUB.script.append({"deltas": [reply], "delay": 0})
        ctx.set_offline(True)
        _send(page, say)
        page.wait_for_function(_HAS, arg=[USER_BUBBLE, say], timeout=10000)
        ctx.set_offline(False)
        # the link is back but the game socket stays refused for about a minute: longer than the line's four retries used to last
        time.sleep(60)
        assert not _sent(say), "nothing is delivered while the game socket is refused"
        snap = page.evaluate("""() => ({
            attempts: window.__wsAttempts.length,
            notDelivered: (document.body.innerText || '').includes('Not delivered'),
        })""")
        assert not snap["notDelivered"], f"the queued line was given up on during the outage: {snap}"
        assert snap["attempts"] <= 12, f"reconnect storm: {snap['attempts']} connect attempts in about a minute"
        # the server is back: the background recovery gets the socket, and the queued line goes out
        page.evaluate("() => { window.__wsMode = 'ok'; }")
        page.wait_for_function("() => window.OrwellWs.isActive()", timeout=60000)
        _wait_settled(page, reply)
        time.sleep(3)  # a second (duplicate) send would have landed by now
        assert len(_sent(say)) == 1, f"the queued line reached the narrator {len(_sent(say))} times, not once"
        assert not page.evaluate("() => (document.body.innerText || '').includes('Not delivered')")
        assert page.input_value("#message") == "", "the line did not come back into the message box"
        n = page.evaluate("(t) => Array.from(document.querySelectorAll('#chat-history .msg.msg-user')).filter(e => (e.textContent||'').includes(t)).length", say)
        assert n == 1, f"the line shows {n} times"
        browser.close()
