"""ORW-1723 (browser gate): a slow start-up state read must not pull a player who already switched chats back onto the game chat.

In the game build the start-up routine (orwellOnboarding.js route()) reads /api/orwell/state and, for a started season, converges the window onto the
canonical game chat (ADR 0012 §3.3). When that first read was slow and the player switched to another chat meanwhile, the convergence still ran and pulled
them back. The fix: the convergence (and the sessions.js start-up ladder) skips when the player switched chats since it began; a window whose player did not
switch still converges.

Real engine + real FE + the scripted stub (the ORW-1306 / m0_3 real stack) + a real Chromium. An init script holds every /api/orwell/state read until the
test releases it, so the slow first read is deterministic, not a timing accident. Roles only.
"""
from __future__ import annotations

import pytest

from test_m0_3_midgen_join import (  # noqa: F401  (the shared real-stack fixture + the per-test fresh stub queue)
    _stack, _fresh_stub_script, _canon, _post_form,
)

pytestmark = pytest.mark.browser

# Holds every read of the held path (/api/orwell/state by default) until window.__orw1723Release(); optionally answers the first N /api/orwell/game-session reads with "nothing bound"
# (so the start-up ladder lands elsewhere and only route()'s convergence can bring the window to the game chat); samples the current chat every 50 ms.
_HOLD = """
(() => {
  const real = window.fetch.bind(window);
  let release; const gate = new Promise((r) => { release = r; });
  const s = window.__orw1723 = { holdPath: '/api/orwell/state', held: 0, released: false, blankGs: 0, gsAfter: 0, gsDone: 0, seen: [] };
  window.__orw1723Release = () => { s.released = true; release(); };
  const path = (input) => { try { return new URL(typeof input === 'string' ? input : (input && input.url) || '', location.href).pathname; } catch (_) { return ''; } };
  window.fetch = async function (input, init) {
    const p = path(input);
    if (p === s.holdPath && !s.released) { s.held++; await gate; }
    if (p === '/api/orwell/game-session') {
      if (s.blankGs > 0) {
        s.blankGs--;
        return new Response(JSON.stringify({ sessionId: null }), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      if (s.released) { s.gsAfter++; const r = await real(input, init); s.gsDone++; return r; }
    }
    return real(input, init);
  };
  setInterval(() => {
    const sm = window.sessionModule; const cur = sm && sm.getCurrentSessionId ? sm.getCurrentSessionId() : null;
    if (s.seen[s.seen.length - 1] !== cur) s.seen.push(cur);
  }, 50);
})();
"""


def _launch(pw):
    try:
        return pw.chromium.launch()
    except Exception as e:
        pytest.skip(f"chromium unavailable: {e}")


def _other_chat(stack, name):
    other = _post_form(stack["fe"], "/api/session", {"name": name, "model": "stub-narrator", "skip_validation": "true", "endpoint_id": stack["endpoint_id"]}).get("id")
    assert other, "could not create a second chat"
    return other


def _ctx(browser, blank_gs=0, hold_path="/api/orwell/state"):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    ctx.add_init_script(_HOLD.replace("blankGs: 0", f"blankGs: {int(blank_gs)}").replace("holdPath: '/api/orwell/state'", f"holdPath: '{hold_path}'"))
    return ctx


_CUR = "() => window.sessionModule && window.sessionModule.getCurrentSessionId()"


@pytest.mark.flaky(reruns=0)
def test_a_player_who_switched_during_a_slow_state_read_stays_on_the_other_chat(_stack):
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    canon = _canon(_stack)
    other = _other_chat(_stack, "orw1723-other")
    with sync_playwright() as pw:
        browser = _launch(pw)
        page = _ctx(browser).new_page()
        page.goto(fbase + "/", wait_until="load", timeout=30000)
        page.wait_for_function("() => window.__orw1723.held >= 1", timeout=30000)   # route()'s start-up state read is on hold
        page.wait_for_function("(id) => window.sessionModule && window.sessionModule.getCurrentSessionId() === id", arg=canon, timeout=30000)  # the ladder's pick
        page.evaluate("(s) => window.sessionModule.selectSession(s)", other)      # the player switches chats while the state read is still out
        page.wait_for_function("(s) => window.sessionModule.getCurrentSessionId() === s", arg=other, timeout=20000)
        mark = page.evaluate("() => window.__orw1723.seen.length")
        page.evaluate("() => window.__orw1723Release()")
        page.wait_for_function("() => window.__orw1723.gsDone >= 1", timeout=20000)  # route()'s convergence read the bound game chat
        page.wait_for_timeout(2500)
        seen = page.evaluate("(m) => window.__orw1723.seen.slice(m - 1)", mark)
        cur = page.evaluate(_CUR)
        browser.close()
    assert cur == other, f"the slow start-up state read pulled the player back onto the game chat (chats since the switch: {['game' if x == canon else 'other' if x == other else x for x in seen]})"
    assert canon not in seen, "the window went back to the game chat after the player had switched away"


@pytest.mark.flaky(reruns=0)
def test_a_window_whose_player_did_not_switch_still_converges_on_the_game_chat(_stack):
    """The start-up ladder lands this window on another chat (the binding is not visible to it yet) and the player touches nothing: once the slow state read
    returns, route()'s convergence still opens the canonical game chat (ADR 0012 §3.3). The ladder's own pick is not a player switch."""
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    canon = _canon(_stack)
    other = _other_chat(_stack, "orw1723-landing")
    with sync_playwright() as pw:
        browser = _launch(pw)
        page = _ctx(browser, blank_gs=1000).new_page()
        page.goto(fbase + "/#" + other, wait_until="load", timeout=30000)
        page.wait_for_function("() => window.__orw1723.held >= 1", timeout=30000)
        page.wait_for_function("(id) => window.sessionModule && window.sessionModule.getCurrentSessionId() === id", arg=other, timeout=30000)
        page.wait_for_timeout(500)
        assert page.evaluate(_CUR) == other, "the start-up ladder should have left this window on the other chat"
        page.evaluate("() => { window.__orw1723.blankGs = 0; window.__orw1723Release(); }")
        try:
            page.wait_for_function("(id) => window.sessionModule.getCurrentSessionId() === id", arg=canon, timeout=20000)
        except Exception:
            raise AssertionError(f"a window whose player did not switch never converged on the game chat: {page.evaluate('() => window.__orw1723.seen')}")
        browser.close()


@pytest.mark.flaky(reruns=0)
def test_a_player_who_switched_during_a_slow_session_list_read_stays_on_the_other_chat(_stack):
    """The same shape in the sessions.js start-up ladder: its canonical step (the game chat wins) runs after the session list read; a player who picked a
    chat while that read was out keeps it."""
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    canon = _canon(_stack)
    other = _other_chat(_stack, "orw1723-ladder")
    with sync_playwright() as pw:
        browser = _launch(pw)
        page = _ctx(browser, hold_path="/api/sessions").new_page()
        page.goto(fbase + "/", wait_until="load", timeout=30000)
        page.wait_for_function("() => window.__orw1723.held >= 1", timeout=30000)   # the ladder's session list read is on hold
        page.evaluate("(s) => window.sessionModule.selectSession(s)", other)
        page.wait_for_function("(s) => window.sessionModule.getCurrentSessionId() === s", arg=other, timeout=20000)
        mark = page.evaluate("() => window.__orw1723.seen.length")
        page.evaluate("() => window.__orw1723Release()")
        page.wait_for_function("(s) => !!document.querySelector('.list-item[data-session-id=\"' + s + '\"]')", arg=canon, timeout=20000)  # the ladder has the list
        page.wait_for_timeout(2500)
        seen = page.evaluate("(m) => window.__orw1723.seen.slice(m - 1)", mark)
        cur = page.evaluate(_CUR)
        browser.close()
    assert cur == other and canon not in seen, f"the start-up ladder pulled the player back onto the game chat (chats since the switch: {['game' if x == canon else 'other' if x == other else x for x in seen]})"
