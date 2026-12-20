"""ORW-1733 (browser gate for the ORW-1306 file's ready check): a window whose roster answer is slow is not read before the answer lands.

The chat name-link pass marks each bubble with the roster it linked names against (`data-ow-names`), from the window's roster cache (refreshed on gamechanged). The
roster grows during a test, and under load the ORW-1306 file read a window before its refresh had landed: its bubble then differed from the other window's, or from a
reload, by one houseguest (CI and local runs, about 3 of 18 under load). The ready check now waits for the window's cache to hold the engine's roster as the server
serves it, and for the pass to have run on the bubble with it.

Built, not waited for: the second window's roster answers are held until every other ready signal holds (the reply saved, finalized, inked; no stream, no live holder)
and are let go 3 s later (past the 1.5 s the settle watches for late changes), so a check that reads then sees the window without its roster. Real engine + real FE + the scripted stub + Chromium. Roles only.
"""
from __future__ import annotations

import threading

import pytest

from test_m0_3_midgen_join import (  # noqa: F401  (the shared real-stack fixture + the per-test fresh stub queue)
    _stack, _fresh_stub_script, _canon, _set_hold, _type_send, _wait_stub_took,
)
from test_orw1306_second_window_body_browser import _PROBE, _launch, _open, _script, _settle

pytestmark = pytest.mark.browser

# The window's roster answers wait until the other ready signals have held (then 3 s more). Page-side, so nothing in the test thread has to release them.
_HOLD_ROSTER = """
(() => {
  const real = window.fetch.bind(window);
  const held = [];
  let goAt = null;
  const others = () => {
    const ws = window.OrwellWs, cm = window.chatModule, sm = window.sessionModule, s = window.__rb;
    if (!s || !s.tag || !ws || !ws.isChatSubscribed || !ws.isChatSubscribed()) return false;
    const run = ws.lastRunId && ws.lastRunId();
    if (run != null && !(window.__rbDone || []).includes(run)) return false;
    const cur = sm && sm.getCurrentSessionId && sm.getCurrentSessionId();
    if (cm && cm.hasActiveStream && cm.hasActiveStream(cur)) return false;
    const hist = document.getElementById('chat-history'); if (!hist) return false;
    if (hist.querySelector('.msg.msg-ai[data-live-holder], .msg.msg-ai[data-kept-live], .msg.streaming')) return false;
    const whole = Array.from(hist.querySelectorAll('.msg.msg-ai')).find(x => (x.textContent || '').includes(s.full));
    return !!(whole && whole.dataset.dbId && whole.querySelector('.msg-footer') && whole.hasAttribute('data-apca-lc'));
  };
  const tick = () => {
    if (goAt === null && others()) { goAt = performance.now() + 3000; window.__rosterHeldAtReady = held.length; }
    if (goAt !== null && performance.now() >= goAt) { while (held.length) held.shift()(); return; }
    setTimeout(tick, 20);
  };
  setTimeout(tick, 20);
  window.fetch = (input, init) => {
    const url = typeof input === 'string' ? input : (input && input.url) || '';
    if (!url.includes('/api/orwell/roster') || goAt !== null && performance.now() >= goAt) return real(input, init);
    return new Promise((resolve, reject) => held.push(() => real(input, init).then(resolve, reject)));
  };
})();
"""


@pytest.mark.flaky(reruns=0)
def test_a_window_whose_roster_answer_is_slow_is_read_only_once_it_has_landed(_stack):
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    canon = _canon(_stack)
    gate = threading.Event()
    tag = "rosterslow"
    try:
        with sync_playwright() as pw:
            browser = _launch(pw)
            ctx_a = browser.new_context(viewport={"width": 1280, "height": 800})
            ctx_a.add_init_script(_PROBE)
            ctx_b = browser.new_context(viewport={"width": 1280, "height": 800})
            ctx_b.add_init_script(_PROBE)
            ctx_b.add_init_script(_HOLD_ROSTER)
            a = _open(ctx_a, fbase, canon, tag)
            b = _open(ctx_b, fbase, canon, tag)
            entry = _script(tag, gate, rich=False)
            _type_send(a, "Wait in the kitchen.")
            _wait_stub_took(entry)
            gate.set()
            sa, sb = _settle(a, tag), _settle(b, tag)
            assert b.evaluate("() => window.__rosterHeldAtReady") > 0, "the second window's roster answer must still be held when the other signals hold, for this test to mean anything"
            assert sa["db"] and sa["db"] == sb["db"] and sa["html"] == sb["html"], f"the windows were read on different rosters:\nA: {sa['html']}\nB: {sb['html']}"
            browser.close()
    finally:
        gate.set()
