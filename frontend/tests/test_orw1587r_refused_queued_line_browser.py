"""ORW-1587 (the REFUSED path) - a line queued before a reload, whose send is refused because the new page's socket is not up in time, stays queued; it never bounces into the message box.

After a reload the outbox's first drain runs about 850 ms in. Here the socket's first answer is held past the send's own wait, so the send is refused before it leaves. The queued line must
stay queued (its bubble kept, nothing written into #message) and go out ONCE when the connection answers. Real engine + real FE + the scripted stub + Chromium. Roles only.
"""
from __future__ import annotations

import json
import os
import time

import pytest

from test_m0_3_midgen_join import STUB, _stack  # noqa: F401  (the shared real-stack fixture)
from test_orw191_golden_flows import USER_BUBBLE, _launch, _open, _send, _wait_settled
from test_p0h_day1_clock_e2e import _session

pytestmark = pytest.mark.browser

_HAS = "([sel, t]) => Array.from(document.querySelectorAll(sel)).some(e => (e.textContent||'').includes(t))"

# Every value the message box takes, the socket's mode announcements and every connection notice, recorded from the page's first script on.
_WATCH = r"""
(() => {
  window.__orw1587rBox = []; window.__orw1587rWs = []; window.__orw1587rNotes = [];
  setInterval(() => {
    const m = document.getElementById('message'); if (m && m.value) window.__orw1587rBox.push(m.value);
    if (!document.body) return;
    const t = document.body.innerText || '';
    for (const n of ['blocks the live connection', 'did not answer the live connection']) if (t.includes(n) && !window.__orw1587rNotes.includes(n)) window.__orw1587rNotes.push(n);
  }, 10);
  ['orwell:ws-blocked', 'orwell:ws-active'].forEach((n) => window.addEventListener(n, (e) => window.__orw1587rWs.push(n + ' ' + JSON.stringify(e.detail || null))));
})();
"""

# The queued line's bubble, as the player sees it: its delivery state and its status tag.
_BUBBLE_STATE = """(t) => Array.from(document.querySelectorAll('#chat-history .msg.msg-user')).filter(e => (e.textContent||'').includes(t))
  .map(e => [e.dataset.deliveryState || '', ((e.querySelector('.queued-tag') || {}).textContent || '')])"""


def _queued_line_through_a_slow_answer(stack, hold_s, label):
    """Queue a line offline, reload, hold the new page's first socket answer `hold_s`, release it. Returns what the page did."""
    from playwright.sync_api import sync_playwright

    _session(stack, f"orw1587r-slow-handshake-{label}")
    STUB.script.clear()
    say1, reply1 = f"Slow handshake one {label}: look around.", f"First reply, handshake-one {label}."
    say2, reply2 = f"Slow handshake two {label}: queued.", f"Second reply, handshake-two {label}."
    out = {"say2": say2, "states_during_hold": [], "outbox_during_hold": []}
    tl = {"t0": None, "turn_up": [], "turn_ack": [], "sending_at": None, "narrator_at": None, "late_narrator_at": None}  # timings, seconds after the reload
    with sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context()
        ctx.add_init_script(_WATCH)
        slow = {"on": False, "until": None, "held": []}

        def socket(ws):
            server = ws.connect_to_server()
            def up(m):
                try:
                    f = json.loads(m)
                except Exception:
                    f = {}
                if f.get("t") == "turn" and say2 in json.dumps(f.get("d") or {}) and tl["t0"]:
                    tl["turn_up"].append(round(time.time() - tl["t0"], 2))
                    tl.setdefault("turn_cids", []).append(f.get("cid"))
                server.send(m)

            ws.on_message(up)

            def down(msg):
                try:
                    f = json.loads(msg)
                except Exception:
                    f = {}
                if f.get("t") == "ack" and f.get("cid") in tl.get("turn_cids", []) and tl["t0"]:
                    tl["turn_ack"].append(round(time.time() - tl["t0"], 2))
                if slow["on"] and (slow["until"] is None or slow["held"]):
                    if slow["until"] is None:
                        slow["until"] = time.time() + hold_s  # the first answer to the new page's socket is late
                    slow["held"].append((ws, msg))
                    return
                ws.send(msg)

            server.on_message(down)

        ctx.route_web_socket("**/api/ws/session*", socket)
        page = _open(browser, stack, ctx)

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
        tl["t0"] = time.time()
        page.reload(wait_until="load")

        deadline = time.time() + hold_s + 25
        while time.time() < deadline and STUB.script:
            if slow["held"] and slow["until"] is not None:
                if time.time() >= slow["until"]:
                    while slow["held"]:
                        w, m = slow["held"].pop(0)
                        w.send(m)
                else:
                    seen = page.evaluate(_BUBBLE_STATE, say2)  # the whole hold, not only its end (review of #4318); an unrendered bubble is skipped
                    if seen:
                        out["states_during_hold"].append((round(slow["until"] - time.time(), 2), seen))
                    held = page.evaluate("(t) => Object.keys(sessionStorage).filter(k => k.startsWith('orwell-send-outbox')).map(k => sessionStorage.getItem(k)).filter(v => (v||'').includes(t)).length", say2)
                    out["outbox_during_hold"].append(held)  # how many durable-outbox entries carry the line, sampled through the whole hold
            if tl["sending_at"] is None and ["sending"] in [st[:1] for st in page.evaluate(_BUBBLE_STATE, say2)]:
                tl["sending_at"] = round(time.time() - tl["t0"], 2)  # the outbox handed the line to the send
            page.wait_for_timeout(50)  # also runs the route handlers
        if not STUB.script:
            tl["narrator_at"] = round(time.time() - tl["t0"], 2)
        else:  # diagnostics only: does the line reach the narrator after the deadline (a tight deadline), or never (a drop)?
            late = time.time() + 60
            while time.time() < late and STUB.script:
                page.wait_for_timeout(100)
            if not STUB.script:
                tl["late_narrator_at"] = round(time.time() - tl["t0"], 2)
        tl["narrator_requests_with_line"] = sum(1 for r in list(STUB.requests) if r.get("stream") and r.get("tools") and say2 in json.dumps((r.get("messages") or [])[-1:]))
        tl.pop("t0")
        tl.pop("turn_cids", None)
        out["timeline"] = tl
        if os.environ.get("ORW1587R_DIAG"):
            print(f"\n[orw1587r {label}] {json.dumps(tl)}")
        out.update(answered=slow["until"] is not None, box=page.evaluate("() => window.__orw1587rBox"), ws=page.evaluate("() => window.__orw1587rWs"),
                   notes=page.evaluate("() => window.__orw1587rNotes"), consumed=tl["narrator_at"] is not None,
                   page=page.evaluate("""() => ({ outbox: Object.keys(sessionStorage).filter(k => k.startsWith('orwell-send-outbox')).map(k => sessionStorage.getItem(k)),
                     users: Array.from(document.querySelectorAll('#chat-history .msg.msg-user')).map(e => (e.dataset.deliveryState||'') + ' ' + (e.className) + ' ' + (e.textContent||'').trim().slice(0, 60)),
                     streaming: !!(window.chatModule && window.chatModule.isStreaming && window.chatModule.isStreaming()) })"""))
        if out["consumed"]:
            _wait_settled(page, reply2)
        browser.close()
    return out


def test_a_queued_line_refused_before_it_left_stays_queued_and_never_reaches_the_message_box(_stack):  # noqa: F811
    out = _queued_line_through_a_slow_answer(_stack, 14.0, "refused")  # past the send's 8 s wait: the flushed send is refused before it leaves
    assert out["answered"], "the new page's socket never got an answer to hold"
    assert not any(out["say2"] in v for v in out["box"]), f"the queued line bounced into the message box: {out['box'][-3:]}"
    # The promise is the HOLD: through the whole wait for the answer the refused line sits once in the durable outbox (sampled above). Once the connection answers it goes out, and the outbox may clear on the
    # acknowledgement, so the snapshot after delivery is not the thing to read (main clears it earlier than this test first assumed).
    assert out["outbox_during_hold"], "the hold was never sampled"
    assert set(out["outbox_during_hold"]) == {1}, f"the refused line was not held once in the durable outbox all through the hold: {out['outbox_during_hold']}"
    assert out["consumed"], "the line never went out once the connection answered"
    bubbles = [u for u in out["page"]["users"] if out["say2"] in u]
    assert len(bubbles) == 1, f"the line's bubble was removed or doubled: {out['page']['users']}"
    assert out["timeline"]["narrator_requests_with_line"] <= 1, "the line reached the narrator more than once"
