"""ORW-1727 (browser gate): a window opened just after a run shows that run's reply once, and nothing above the next reply is removed at its settle.

A window opened (or reloaded) within a finished run's buffer window paints the reply from history, and its chat subscribe then replays the same run onto a live
holder: the reply was on screen twice until that run's settle rebuilt the transcript. When the next turn started before that settle had run (the reconcile is
deferred while a stream owns the session), the duplicate sat above the next reply until ITS settle removed it, and the reply moved up one bubble
(CI: "second window: the reply moved after it was first shown: top 636 then [519]").

Real engine + real FE + the scripted stub + a real Chromium. The order is built, not waited for: the second window's chat frames (the replay) are held until its
history paint shows the earlier reply, and its history fetches made after the replay's end-of-run frame are held until the next run's `run-started` edge is on
the page (a server slow to answer the settle's fetch). Roles only; the reply text is a tag.
"""
from __future__ import annotations

import json
import threading

import pytest

from test_m0_3_midgen_join import (  # noqa: F401  (the shared real-stack fixture + the per-test fresh stub queue)
    _stack, _fresh_stub_script, _canon, _set_hold, _type_send, _wait_stub_took, STUB,
)

pytestmark = pytest.mark.browser

# From the page's first paint: the most AI bubbles that carried the earlier reply's tag at once; and, once the next reply's whole text is first on screen, its
# layout top and every later change of it.
_PROBE = """
window.__br = { prior: '', next: '', maxPrior: 0, pos0: null, pos: [] };
const posOf = (el) => { const box = document.getElementById('chat-history'); return el.offsetParent === box ? el.offsetTop : el.offsetTop - box.offsetTop; };
const rec = () => {
  const s = window.__br; const box = document.getElementById('chat-history'); if (!box || !s.prior) return;
  const ai = Array.from(box.querySelectorAll('.msg.msg-ai'));
  const n = ai.filter(e => (e.textContent || '').includes(s.prior)).length; if (n > s.maxPrior) s.maxPrior = n;
  if (!s.next) return;
  const el = ai.find(e => (e.textContent || '').includes(s.next));
  if (!el) return;   // found again on every change: the settle may rebuild the bubble as a new node in the same place
  if (s.pos0 === null) { s.pos0 = posOf(el); return; }
  const p = posOf(el); if (p !== s.pos0 && s.pos[s.pos.length - 1] !== p) s.pos.push(p);
};
window.__br.prior = 'bootrep-prior-01';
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
        page.wait_for_timeout(50)  # also runs the route handlers
    raise AssertionError(f"never happened: {what}")


@pytest.mark.flaky(reruns=0)
def test_a_window_opened_after_a_run_shows_its_reply_once_and_the_next_reply_never_moves(_stack):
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
        # The earlier run (a rich one, as in the ORW-1306 file's order), settled. Its buffer stays for the default grace, so a window opened now replays it.
        STUB.script.append({"tool_calls": [{"name": "whereabouts", "args": {}}]})
        STUB.script.append({"deltas": ["bootrep-prior-00 the lights dim. ", "bootrep-prior-01 the hall is empty."], "delay": 0})
        _type_send(a, "Look around the hall.")
        _settled(a, "bootrep-prior-01")

        # Window B. Its socket holds the chat channel's frames (the replay of the earlier run) until the history paint is on screen, the order a window meets when
        # the history answers first; and once that replay has ended, the history fetches of its settle are held until the next run's edge is on the page.
        seen = {"painted": False, "chat": [], "replay_done": False, "turn": False, "released": False, "held": []}
        lock = threading.Lock()
        ctx_b = browser.new_context(viewport={"width": 1280, "height": 800})
        ctx_b.add_init_script(_PROBE)
        sock = {}

        def socket(ws):
            server = ws.connect_to_server()
            sock["ws"] = ws

            def down(msg):
                try:
                    f = json.loads(msg)
                except Exception:
                    f = {}
                d = f.get("d") or {}
                with lock:
                    if not seen["painted"] and f.get("ch") == "chat" and f.get("t") in ("ack", "event"):
                        seen["chat"].append(msg)
                        return
                ws.send(msg)
                with lock:
                    if f.get("t") == "state" and d.get("reason") == "run-started" and seen["turn"] and d.get("runId") is not None:
                        seen["released"] = True   # the next run's edge is on the page: the slow answers may arrive now (sent from the test thread, below)

            ws.on_message(lambda m: server.send(m))
            server.on_message(down)

        def history(route):
            with lock:
                if seen["replay_done"] and not seen["released"]:
                    seen["held"].append(route)
                    return
            route.continue_()

        ctx_b.route_web_socket("**/api/ws/session*", socket)
        ctx_b.route("**/api/history/**", history)
        b = _open(ctx_b, fbase, canon)
        b.wait_for_function("() => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai:not([data-live-holder])')).some(e => (e.textContent || '').includes('bootrep-prior-01'))",
                            timeout=30000)
        for _ in range(600):   # pass the held replay on, in order, through its end-of-run frame; frames that arrive meanwhile join the queue
            with lock:
                msg = seen["chat"].pop(0) if seen["chat"] else None
                if msg is None and seen["replay_done"]:
                    seen["painted"] = True
                    break
                if msg is not None and (json.loads(msg).get("d") or {}).get("done"):
                    seen["replay_done"] = True   # from here the settle's history fetch is slow
            if msg is None:
                b.wait_for_timeout(50)
            else:
                sock["ws"].send(msg)
        assert seen["painted"], "the second window's chat subscribe did not replay the earlier run (its buffer was gone)"
        b.evaluate("() => { window.__br.next = 'bootrep-next-01'; }")

        entry = {"deltas": ["bootrep-next-00 a door opens. ", "bootrep-next-01 someone walks in."], "delay": 0, "gate": gate}
        STUB.script.append(entry)
        with lock:
            seen["turn"] = True
        _type_send(a, "Wait by the door.")
        _wait_stub_took(entry)
        _pump_until(b, lambda: seen["released"], "the next run's edge reached the second window", 30000)
        with lock:
            held, seen["held"] = seen["held"], []
        for r in held:
            r.continue_()
        gate.set()
        _settled(b, "bootrep-next-01")
        b.wait_for_timeout(1500)  # a late reconcile lands inside this window and is caught by the probe
        st = b.evaluate("() => ({ maxPrior: window.__br.maxPrior, pos0: window.__br.pos0, pos: window.__br.pos })")
        assert st["maxPrior"] == 1, f"second window: the earlier reply was on screen {st['maxPrior']} times at once (history + the replay of its run)"
        assert st["pos"] == [], f"second window: the reply moved after it was first shown: top {st['pos0']} then {st['pos']}"
        browser.close()
