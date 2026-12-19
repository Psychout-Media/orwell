"""ORW-1725 (part 2, browser gate): a second window opened just after a run never keeps an empty waiting bubble above the next reply.

CI once showed the second window's reply move up 117 px after it was first shown (ORW-1306 file, plain turn after a rich one). Hypothesis: window B opens while the
state channel's ring still holds the previous run's `run-started` edge. The replayed edge mounts a speculative observer holder with a spinner and re-subscribes the chat
channel; that subscribe's empty ack is what tears the holder down again. If the NEXT run's own `run-started` edge reaches B first, the run boundary resets the round,
leaves the earlier (non-rich) holder in the transcript and mounts a second one for the new reply: an empty bubble sits above the reply until the settle removes it.

Real engine + real FE + the scripted stub + a real Chromium. The order is built, not waited for: B's socket holds the chat subscribe that the stale edge triggers
until the new run's edge has been passed to the page (a server that answered that subscribe late). Roles only; the reply text is a tag, never player text.
"""
from __future__ import annotations

import json
import os
import threading

import pytest

from test_m0_3_midgen_join import (  # noqa: F401  (the real-stack boot + the per-test fresh stub queue)
    _boot_stack, _fresh_stub_script, _canon, _set_hold, _type_send, _wait_stub_took, STUB,
)

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def _stack():
    """The shared real stack, with the finished-run buffer kept 2 s instead of 180 s: a window opened a few seconds after a run then meets what a window opened
    minutes after one meets in play (the run's buffer gone, its `run-started` edge still in the state channel's ring)."""
    old = os.environ.get("ORWELL_EVICT_GRACE_S")
    os.environ["ORWELL_EVICT_GRACE_S"] = "2"
    try:
        gen = _boot_stack()
        stack = next(gen)
    finally:
        if old is None:
            os.environ.pop("ORWELL_EVICT_GRACE_S", None)
        else:
            os.environ["ORWELL_EVICT_GRACE_S"] = old
    yield stack
    for _ in gen:
        pass


# At the moment the reply's whole text is first on screen, and at every change after it: the AI bubbles above the reply that carry no text (an empty waiting holder),
# and the reply's layout top.
_PROBE = """
window.__sh = { tag: '', full: '', first: null, emptyAbove0: null, emptyAbove: 0, pos0: null, pos: [] };
const posOf = (el) => { const box = document.getElementById('chat-history'); return el.offsetParent === box ? el.offsetTop : el.offsetTop - box.offsetTop; };
const emptyAbove = (el) => { const box = document.getElementById('chat-history'); const out = [];
  for (const h of box.querySelectorAll('.msg.msg-ai')) { if (h === el) break;
    const body = h.querySelector('.body'); if (!((body ? body.textContent : '') || '').trim()) out.push(h.outerHTML.slice(0, 160)); }
  return out; };
const rec = () => {
  const s = window.__sh; if (!s.tag) return;
  const box = document.getElementById('chat-history'); if (!box) return;
  const el = Array.from(box.querySelectorAll('.msg.msg-ai')).find(e => (e.textContent || '').includes(s.full));
  if (!s.first) { if (!el) return; s.first = el; s.pos0 = posOf(el); s.emptyAbove0 = emptyAbove(el); return; }
  if (!s.first.isConnected) return;
  if (emptyAbove(s.first).length) s.emptyAbove += 1;
  const p = posOf(s.first); if (p !== s.pos0 && s.pos[s.pos.length - 1] !== p) s.pos.push(p);
};
document.addEventListener('DOMContentLoaded', () => {
  new MutationObserver(rec).observe(document.getElementById('chat-history') || document.body, { subtree: true, childList: true, characterData: true });
});
"""

_IDLE_JS = ("() => { const cm = window.chatModule, sm = window.sessionModule; const cur = sm && sm.getCurrentSessionId && sm.getCurrentSessionId();"
            " return !(cm && cm.hasActiveStream && cm.hasActiveStream(cur)); }")


def _launch(pw):
    try:
        return pw.chromium.launch()
    except Exception as e:
        pytest.skip(f"chromium unavailable: {e}")


def _open(ctx, fbase, canon):
    page = ctx.new_page()
    page.goto(fbase + "/", wait_until="load", timeout=30000)
    page.wait_for_function("(id) => window.sessionModule && window.sessionModule.getCurrentSessionId() === id", arg=canon, timeout=30000)
    return page


def _settled(page, tag):
    page.wait_for_function("(t) => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).some(x => (x.textContent || '').includes(t) && x.dataset.dbId"
                           " && x.querySelector('.msg-footer'))", arg=tag, timeout=60000)
    page.wait_for_function(_IDLE_JS, timeout=30000)


def _pump_until(page, done, what, timeout_ms=30000):
    for _ in range(timeout_ms // 50):
        if done():
            return
        page.wait_for_timeout(50)  # also runs the socket route handlers
    raise AssertionError(f"never happened: {what}")


@pytest.mark.flaky(reruns=0)
def test_a_window_opened_after_a_run_shows_no_empty_bubble_above_the_next_reply(_stack):
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    canon = _canon(_stack)
    gate = threading.Event()
    try:
        _run(sync_playwright, fbase, canon, gate)
    finally:
        gate.set()


def _run(sync_playwright, fbase, canon, gate):
    with sync_playwright() as pw:
        browser = _launch(pw)
        a = _open(browser.new_context(viewport={"width": 1280, "height": 800}), fbase, canon)
        # The earlier run: a rich one (a tool round, then the prose), settled. Its `run-started` edge stays in the state channel's ring.
        STUB.script.append({"tool_calls": [{"name": "whereabouts", "args": {}}]})
        STUB.script.append({"deltas": ["stalehold-prior-00 the lights dim. ", "stalehold-prior-01 the hall is empty."], "delay": 0})
        _type_send(a, "Look around the hall.")
        _settled(a, "stalehold-prior-01")
        a.wait_for_timeout(4000)  # past the 2 s buffer grace: the earlier run is evicted, its edge stays in the ring

        # Window B: its socket records the state channel's run-started edges and holds the chat subscribe the replayed (stale) edge triggers.
        seen = {"held": None, "turn": False, "released": False, "edges": 0}
        lock = threading.Lock()
        ctx_b = browser.new_context(viewport={"width": 1280, "height": 800})
        ctx_b.add_init_script(_PROBE)

        def socket(ws):
            server = ws.connect_to_server()

            def up(msg):
                try:
                    f = json.loads(msg)
                except Exception:
                    f = {}
                with lock:
                    if (f.get("t") == "subscribe" and f.get("ch") == "chat" and seen["edges"] and seen["held"] is None and not seen["released"]):
                        seen["held"] = msg   # the stale edge's re-attach: the server gets it late
                        return
                server.send(msg)

            def down(msg):
                try:
                    f = json.loads(msg)
                except Exception:
                    f = {}
                d = f.get("d") or {}
                ws.send(msg)
                with lock:
                    if f.get("t") == "state" and d.get("reason") == "run-started":
                        seen["edges"] += 1
                        # Only the NEXT run's edge releases it (the ring replays the stale, id-less edge again on every state re-subscribe).
                        if seen["held"] is not None and seen["turn"] and d.get("runId") is not None:
                            held, seen["held"], seen["released"] = seen["held"], None, True
                            server.send(held)   # the new run's edge is on the page: now the late subscribe reaches the server

            ws.on_message(up)
            server.on_message(down)

        ctx_b.route_web_socket("**/api/ws/session*", socket)
        b = _open(ctx_b, fbase, canon)
        _pump_until(b, lambda: seen["held"] is not None, "the replayed run-started edge re-subscribed the chat channel", 15000)
        # The replayed edge mounted the speculative waiting holder (the state the race starts from; without it this test would prove nothing).
        b.wait_for_function("() => document.querySelectorAll('#chat-history .msg.msg-ai[data-live-holder]').length === 1", timeout=15000)
        b.evaluate("() => { window.__sh.tag = 'stalehold-next'; window.__sh.full = 'stalehold-next-01'; }")

        # The next turn (plain, held until checked) starts while B's re-attach is still unanswered.
        entry = {"deltas": ["stalehold-next-00 a door opens. ", "stalehold-next-01 someone walks in."], "delay": 0, "gate": gate}
        STUB.script.append(entry)
        with lock:
            seen["turn"] = True
        _type_send(a, "Wait by the door.")
        _wait_stub_took(entry)
        _pump_until(b, lambda: seen["released"], "the next run's edge reached the second window", 30000)
        gate.set()
        _settled(b, "stalehold-next-01")
        b.wait_for_timeout(1500)  # a late reconcile lands inside this window and is caught by the probe
        st = b.evaluate("() => window.__sh")
        assert st["emptyAbove0"] == [], f"second window: an empty bubble sat above the reply when it was first shown: {st['emptyAbove0']}"
        assert st["emptyAbove"] == 0, f"second window: an empty bubble sat above the reply after it was shown ({st['emptyAbove']} samples)"
        assert st["pos"] == [], f"second window: the reply moved after it was first shown: top {st['pos0']} then {st['pos']}"
        browser.close()
