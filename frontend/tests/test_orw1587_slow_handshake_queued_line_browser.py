"""ORW-1587 - a line queued before a reload must not bounce back into the message box when the server is slow to answer the new page's socket.

Live shape: a line queued offline goes out from the NEXT page, as its first send. On a busy server the new socket opened at once but the answer to its hello took over three seconds; the
page read that as "this network blocks the live connection" (a permanent fallback), the queued line's send found no socket, and the line was taken out of the queue and put back in the box
with the blocked-network notice. A socket that is open and only waiting for a slow answer is a slow server, not a blocked network: the page waits for it, the line stays queued and reads
"sending…", and it goes out when the answer comes (prod has had stalls well past the send's old 8 s wait, hence the 10 s case).
Real engine + real FE + the scripted stub + a real Chromium; the slow server is played by holding the socket's first answer. Roles only.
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
  window.__orw1587Box = []; window.__orw1587Ws = []; window.__orw1587Notes = [];
  setInterval(() => {
    const m = document.getElementById('message'); if (m && m.value) window.__orw1587Box.push(m.value);
    if (!document.body) return;
    const t = document.body.innerText || '';
    for (const n of ['blocks the live connection', 'did not answer the live connection']) if (t.includes(n) && !window.__orw1587Notes.includes(n)) window.__orw1587Notes.push(n);
  }, 10);
  ['orwell:ws-blocked', 'orwell:ws-active'].forEach((n) => window.addEventListener(n, (e) => window.__orw1587Ws.push(n + ' ' + JSON.stringify(e.detail || null))));
})();
"""

# The queued line's bubble, as the player sees it: its delivery state and its status tag.
_BUBBLE_STATE = """(t) => Array.from(document.querySelectorAll('#chat-history .msg.msg-user')).filter(e => (e.textContent||'').includes(t))
  .map(e => [e.dataset.deliveryState || '', ((e.querySelector('.queued-tag') || {}).textContent || '')])"""


def _queued_line_through_a_slow_answer(stack, hold_s, label):
    """Queue a line offline, reload, hold the new page's first socket answer `hold_s`, release it. Returns what the page did."""
    from playwright.sync_api import sync_playwright

    _session(stack, f"orw1587-slow-handshake-{label}")
    STUB.script.clear()
    say1, reply1 = f"Slow handshake one {label}: look around.", f"First reply, handshake-one {label}."
    say2, reply2 = f"Slow handshake two {label}: queued.", f"Second reply, handshake-two {label}."
    out = {"say2": say2, "states_during_hold": []}
    tl = {"t0": None, "turn_up": [], "turn_ack": [], "sending_at": None, "narrator_at": None, "late_narrator_at": None}  # timings, seconds after the reload
    with sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context()
        ctx.add_init_script(_WATCH)
        slow = {"on": False, "until": None, "held": []}

        def socket(ws):
            server = ws.connect_to_server()
            # ORW-1714: hold only the NEW page's socket. The old page's socket stays routed through the reload and, under load, the server still answers it then (a late ack or pong):
            # holding that answer started the hold clock at the reload, not at the new socket's first answer, so a page that took 2-5 s to boot had its answer held well under hold_s
            # and the line's hand-over landed in the hold's last 3 s, or after it.
            new_page = tl["t0"] is not None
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
                if new_page and slow["on"] and (slow["until"] is None or slow["held"]):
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
        if os.environ.get("ORW1587_DIAG"):
            print(f"\n[orw1587 {label}] {json.dumps(tl)}")
        out.update(answered=slow["until"] is not None, box=page.evaluate("() => window.__orw1587Box"), ws=page.evaluate("() => window.__orw1587Ws"),
                   notes=page.evaluate("() => window.__orw1587Notes"), consumed=tl["narrator_at"] is not None,
                   page=page.evaluate("""() => ({ outbox: Object.keys(sessionStorage).filter(k => k.startsWith('orwell-send-outbox')).map(k => sessionStorage.getItem(k)),
                     users: Array.from(document.querySelectorAll('#chat-history .msg.msg-user')).map(e => (e.dataset.deliveryState||'') + ' ' + (e.className) + ' ' + (e.textContent||'').trim().slice(0, 60)),
                     streaming: !!(window.chatModule && window.chatModule.isStreaming && window.chatModule.isStreaming()) })"""))
        if out["consumed"]:
            _wait_settled(page, reply2)
        browser.close()
    return out


def _assert_sent_not_bounced(out):
    assert out["answered"], "the new page's socket never got an answer to hold"
    assert not any(out["say2"] in v for v in out["box"]), f"the queued line came back into the message box: {out['box'][-3:]} (socket: {out['ws']})"
    assert not any(e.startswith("orwell:ws-blocked") for e in out["ws"]), f"a slow answer was taken for a blocked network: {out['ws']}"
    assert not out["notes"], f"a connection notice showed for a slow answer: {out['notes']}"
    assert out["consumed"], f"the narrator never got the queued line (timeline after the reload: {out['timeline']}; socket: {out['ws']}; page: {out['page']})"


@pytest.mark.flaky(reruns=0)
def test_a_queued_line_is_sent_when_the_new_pages_socket_answers_slowly(_stack):  # noqa: F811
    _assert_sent_not_bounced(_queued_line_through_a_slow_answer(_stack, 5.0, "5s"))  # over the page's 3 s first-answer budget


@pytest.mark.flaky(reruns=0)
def test_a_queued_line_waits_out_a_ten_second_answer_and_shows_it_is_sending(_stack):  # noqa: F811
    out = _queued_line_through_a_slow_answer(_stack, 10.0, "10s")  # past the send's old 8 s wait for a first connect
    _assert_sent_not_bounced(out)
    samples = out["states_during_hold"]  # (seconds left in the hold, [[deliveryState, tag]]), the whole hold
    sending = [["sending", "sending…"]]
    first = next((i for i, (_, s) in enumerate(samples) if s == sending), None)
    assert first is not None, f"the queued line never read as sending while the server was slow: {samples[-3:]}"
    # Before the outbox hands it to the send it reads queued; from then until the answer comes it must read sending, never anything else.
    assert all(s[0][0] == "queued" for _, s in samples[:first]), f"before the hand-over the line read something other than queued: {samples[:first][-3:]}"
    later = [(left, s) for left, s in samples[first:] if s != sending]
    assert not later, f"once sending, the line stopped reading as sending during the hold: {later[:3]}"
    assert samples[first][0] >= 3.0, f"the line read as sending only for the last {samples[first][0]} s of the hold"
