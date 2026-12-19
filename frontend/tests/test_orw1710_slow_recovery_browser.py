"""ORW-1710 - background recovery gets the live connection back from a server that is only slow to accept it.

After a blocked-network verdict the page retries in the background (ORW-721). Two ways that recovery used to stop for good, each played against the real stack:
1. The first connect takes longer than the first-connect grace (CONNECT_MAX_MS, 20 s), so the page falls back; from then on the server is only slow (every connect opens 5 s late). A recovery
   attempt was closed at the 3 s hello budget, before its open, so the page never went live while a reload would have. Now a recovery attempt waits out the open like a first connect, quietly
   (no second slow notice, no second blocked notice), and the page goes live with no reload.
2. A wake (the page coming back online) while the player is between chats (no chat id) cleared the recovery timer without re-arming it, so the page stopped trying until the next wake or send.
   Now the timer is re-armed and the tries go on, still on the 2/5/10/20 s backoff.
The server's behaviour is played by the ORW-721 page-side shim around `WebSocket` (each connect takes the next plan entry). Real engine + real FE + the scripted stub + a real Chromium. Roles only.
"""
from __future__ import annotations

import time

import pytest

from test_m0_3_midgen_join import _stack  # noqa: F401  (the shared real-stack fixture)
from test_orw191_golden_flows import _launch, _open
from test_orw721_slow_connect_notice_and_recovery_browser import _ctx
from test_p0h_day1_clock_e2e import _session

pytestmark = pytest.mark.browser


def test_recovery_reaches_a_server_that_is_only_slow_to_accept(_stack):  # noqa: F811
    from playwright.sync_api import sync_playwright

    _session(_stack, "orw1710-slow-recovery")
    with sync_playwright() as pw:
        browser = _launch(pw)
        # the first connect opens 25 s late (past the 20 s grace: the blocked verdict); every later connect opens 5 s late (a slow server, well inside the grace)
        ctx = _ctx(browser, [{"delay_ms": 25000}] + [{"delay_ms": 5000}] * 30)
        page = _open(browser, _stack, ctx)
        page.wait_for_function("() => window.OrwellWs.mode() === 'fallback'", timeout=40000)
        page.wait_for_function("() => window.OrwellWs.mode() === 'ws' && window.OrwellWs.isActive()", timeout=60000)
        assert page.evaluate("() => window.__orw721Marker") == "same-page", "the page was reloaded"
        events = page.evaluate("() => window.__orw721Events")
        assert len([e for e in events if e.startswith("orwell:ws-blocked")]) == 1, f"a recovery attempt announced the blocked network again: {events}"
        assert len([e for e in events if e.startswith("orwell:ws-slow")]) == 1, f"a recovery attempt announced the slow connect again: {events}"
        attempts = page.evaluate("() => window.__wsAttempts")
        # bounded: the first connect, then the background tries one at a time (2 s, 5 s, ... apart) - the first slow one gets through
        assert 2 <= len(attempts) <= 3, f"expected the first connect and one or two recovery tries: {attempts}"
        browser.close()


def test_a_wake_between_chats_does_not_stop_background_recovery(_stack):  # noqa: F811
    from playwright.sync_api import sync_playwright

    _session(_stack, "orw1710-recovery-no-chat-id")
    with sync_playwright() as pw:
        browser = _launch(pw)
        ctx = _ctx(browser, [{"refuse": True}] * 200)  # the server refuses every connect
        page = _open(browser, _stack, ctx)
        page.wait_for_function("() => window.OrwellWs.mode() === 'fallback'", timeout=20000)
        sid = page.evaluate("() => window.sessionModule.getCurrentSessionId()")
        assert sid, "the page has a chat"
        # the player is between chats when the page comes back online, then picks the chat again
        page.evaluate("() => { window.sessionModule.setCurrentSessionId(null); window.dispatchEvent(new Event('online')); }")
        page.evaluate("(s) => window.sessionModule.selectSession(s)", sid)
        n0 = page.evaluate("() => window.__wsAttempts.length")
        # with no further wake or send, the background tries go on (the backoff caps one try at 20 s +20%)
        page.wait_for_function(f"() => window.__wsAttempts.length >= {n0 + 2}", timeout=60000)
        assert page.evaluate("() => window.OrwellWs.mode()") in ("fallback", "idle", "negotiating")
        # still bounded: no storm while every connect is refused
        time.sleep(5)
        assert page.evaluate("() => window.__wsAttempts.length") <= n0 + 6, page.evaluate("() => window.__wsAttempts")
        browser.close()
