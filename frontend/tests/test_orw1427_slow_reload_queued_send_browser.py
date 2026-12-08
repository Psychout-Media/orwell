"""ORW-1427 - a line sent while the page is still loading from a slow server must not leave the page "streaming" for good.

Live shape: a line queued offline goes out right after a reload. The socket replays the PREVIOUS run (its save included) onto the new reply holder, the late history paint then removes that holder as an old
message, and the next reply frame mounted a fresh round that no longer carried the turn's release: every later line sat "queued" and never reached the narrator.
Real engine + real FE + the scripted stub + a real Chromium; the server's slowness is played by holding the socket's replay and the boot history answer. Roles only.
"""
from __future__ import annotations

import json

import pytest

from test_m0_3_midgen_join import STUB, _stack  # noqa: F401  (the shared real-stack fixture)
from test_orw191_golden_flows import USER_BUBBLE, _launch, _open, _send, _wait_settled
from test_p0h_day1_clock_e2e import _session

pytestmark = pytest.mark.browser

_HAS = "([sel, t]) => Array.from(document.querySelectorAll(sel)).some(e => (e.textContent||'').includes(t))"


def _pump_until(page, done, what, timeout_ms=30000):
    for _ in range(timeout_ms // 50):
        if done():
            return
        page.wait_for_timeout(50)  # also runs the route handlers
    raise AssertionError(f"never happened: {what}")


@pytest.mark.flaky(reruns=0)
def test_a_queued_line_sent_during_a_slow_reload_leaves_the_next_line_sendable(_stack):  # noqa: F811
    from playwright.sync_api import sync_playwright

    _session(_stack, "orw1427-slow-reload")
    STUB.script.clear()
    say1, reply1 = "Slow reload one: look around.", "First reply, slow-one."
    say2, reply2 = "Slow reload two: queued.", "Second reply, slow-two."
    say3, reply3 = "Slow reload three: after it.", "Third reply, slow-three."
    with sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context()
        slow = {"on": False, "turn_sent": False, "replay": [], "history": []}

        def socket(ws):
            server = ws.connect_to_server()

            def up(msg):
                if slow["on"] and json.loads(msg).get("t") == "turn":
                    slow["turn_sent"] = True
                server.send(msg)

            def down(msg):
                f = json.loads(msg)
                if slow["on"] and not slow["turn_sent"] and f.get("t") == "event" and f.get("ch") == "chat":
                    slow["replay"].append(msg)  # the previous run's replay arrives late: after the new line has gone up
                    return
                while slow["turn_sent"] and slow["replay"]:
                    ws.send(slow["replay"].pop(0))
                ws.send(msg)

            ws.on_message(up)
            server.on_message(down)

        def history(route):
            if slow["on"] and not slow["history"] and "limit=" not in route.request.url:
                slow["history"].append(route)  # the boot paint's answer is held
            else:
                route.continue_()

        ctx.route_web_socket("**/api/ws/session*", socket)
        ctx.route("**/api/history/**", history)
        page = _open(browser, _stack, ctx)

        STUB.script.append({"deltas": [reply1], "delay": 0})
        _send(page, say1, len(STUB.script))
        _wait_settled(page, reply1)

        page.evaluate("() => { window.__orwellOutboxHoldDrain = true; }")  # the queued line goes out from the NEXT page
        ctx.set_offline(True)
        _send(page, say2)
        page.wait_for_function(_HAS, arg=[USER_BUBBLE, say2], timeout=10000)
        ctx.set_offline(False)
        STUB.script.append({"deltas": [reply2], "delay": 6})  # a slow narrator: the reply comes after the late history paint
        slow["on"] = True
        page.reload(wait_until="load")

        _pump_until(page, lambda: slow["turn_sent"], "the queued line went up after the reload")
        _pump_until(page, lambda: slow["history"], "the boot asked for the history")
        page.wait_for_timeout(500)  # the replay (sent on with the turn's ack) has landed on the waiting reply
        slow["history"][0].continue_()

        _wait_settled(page, reply2)
        STUB.script.append({"deltas": [reply3], "delay": 0})
        _send(page, say3)
        _pump_until(page, lambda: not STUB.script, "the narrator got the next line (it sat queued)")
        _wait_settled(page, reply3)
        browser.close()


@pytest.mark.flaky(reruns=0)
def test_a_reply_holder_removed_mid_turn_still_ends_the_turn(_stack):  # noqa: F811
    """Whatever repaint takes the waiting reply off the page, the turn still ends and the next line goes."""
    from playwright.sync_api import sync_playwright

    _session(_stack, "orw1427-holder-removed")
    STUB.script.clear()
    say1, reply1 = "Removed holder one.", "First reply, gone-one."
    say2, reply2 = "Removed holder two.", "Second reply, gone-two."
    with sync_playwright() as pw:
        browser = _launch(pw)
        page = _open(browser, _stack)
        STUB.script.append({"deltas": [reply1], "delay": 4})
        _send(page, say1, len(STUB.script))
        page.evaluate("() => document.querySelectorAll('#chat-history .msg.msg-ai.streaming').forEach(e => e.remove())")
        _wait_settled(page, reply1)
        STUB.script.append({"deltas": [reply2], "delay": 0})
        _send(page, say2)
        _pump_until(page, lambda: not STUB.script, "the narrator got the next line (it sat queued)")
        _wait_settled(page, reply2)
        browser.close()
