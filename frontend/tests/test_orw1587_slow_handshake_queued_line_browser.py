"""ORW-1587 - a line queued before a reload must not bounce back into the message box when the server is slow to answer the new page's socket.

Live shape: a line queued offline goes out from the NEXT page, as its first send. On a busy server the new socket opened at once but the answer to its hello took over three seconds; the
page read that as "this network blocks the live connection" (a permanent fallback), the queued line's send found no socket, and the line was taken out of the queue and put back in the box
with the blocked-network notice. A socket that is open and only waiting for a slow answer is a slow server, not a blocked network: the page now waits for it (bounded) and the line is sent.
Real engine + real FE + the scripted stub + a real Chromium; the slow server is played by holding the socket's first answer. Roles only.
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

# Every value the message box takes, and the socket's mode announcements, recorded from the page's first script on.
_WATCH = r"""
(() => {
  window.__orw1587Box = []; window.__orw1587Ws = [];
  setInterval(() => { const m = document.getElementById('message'); if (m && m.value) window.__orw1587Box.push(m.value); }, 10);
  ['orwell:ws-blocked', 'orwell:ws-active'].forEach((n) => window.addEventListener(n, (e) => window.__orw1587Ws.push(n + ' ' + JSON.stringify(e.detail || null))));
})();
"""

HOLD_S = 5.0  # over the page's 3 s first-answer budget, well under the send's 8 s wait


@pytest.mark.flaky(reruns=0)
def test_a_queued_line_is_sent_when_the_new_pages_socket_answers_slowly(_stack):  # noqa: F811
    from playwright.sync_api import sync_playwright

    _session(_stack, "orw1587-slow-handshake")
    STUB.script.clear()
    say1, reply1 = "Slow handshake one: look around.", "First reply, handshake-one."
    say2, reply2 = "Slow handshake two: queued.", "Second reply, handshake-two."
    with sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context()
        ctx.add_init_script(_WATCH)
        slow = {"on": False, "until": None, "held": []}

        def socket(ws):
            server = ws.connect_to_server()
            ws.on_message(lambda m: server.send(m))

            def down(msg):
                if slow["on"] and (slow["until"] is None or slow["held"]):
                    if slow["until"] is None:
                        slow["until"] = time.time() + HOLD_S  # the first answer to the new page's socket is late
                    slow["held"].append((ws, msg))
                    return
                ws.send(msg)

            server.on_message(down)

        ctx.route_web_socket("**/api/ws/session*", socket)
        page = _open(browser, _stack, ctx)

        STUB.script.append({"deltas": [reply1], "delay": 0})
        _send(page, say1, len(STUB.script))
        _wait_settled(page, reply1)

        page.evaluate("() => { window.__orwellOutboxHoldDrain = true; }")  # the queued line goes out from the NEXT page
        ctx.set_offline(True)
        _send(page, say2)
        page.wait_for_function(_HAS, arg=[USER_BUBBLE, say2], timeout=10000)
        ctx.set_offline(False)
        STUB.script.append({"deltas": [reply2], "delay": 0})
        slow["on"] = True
        page.reload(wait_until="load")

        deadline = time.time() + 30
        while time.time() < deadline and STUB.script:
            if slow["held"] and slow["until"] is not None and time.time() >= slow["until"]:
                while slow["held"]:
                    w, m = slow["held"].pop(0)
                    w.send(m)
            page.wait_for_timeout(50)  # also runs the route handlers
        box = page.evaluate("() => window.__orw1587Box")
        ws_events = page.evaluate("() => window.__orw1587Ws")
        assert slow["until"] is not None, "the new page's socket never got an answer to hold"
        assert not any(say2 in v for v in box), f"the queued line came back into the message box: {box[-3:]} (socket: {ws_events})"
        assert not any(e.startswith("orwell:ws-blocked") for e in ws_events), f"a slow answer was taken for a blocked network: {ws_events}"
        assert not STUB.script, f"the narrator never got the queued line (socket: {ws_events})"
        _wait_settled(page, reply2)
        browser.close()
