"""ORW-1773 - the first chat turn after page load renders its reply, and the socket never sends a bind with no chat id.

Live rehearsal: one second after page load the window's `orwell:gamechanged` listener re-bound the socket while the window had no chat id yet; the server
refused it `bad-request` and the casting replies did not show in that browser for minutes. Here the window's chat id is hidden for a moment, a game change
fires, the id returns, and the first line goes: no bind frame may carry an empty id, the server may refuse nothing, and the reply must settle on the page.
Real engine + real FE + the scripted stub + a real Chromium. Roles only."""
from __future__ import annotations

import json

import pytest

from test_m0_3_midgen_join import STUB, _stack  # noqa: F401  (the shared real-stack fixture)
from test_orw191_golden_flows import _launch, _open, _send, _wait_settled
from test_p0h_day1_clock_e2e import _session

pytestmark = pytest.mark.browser


@pytest.mark.flaky(reruns=0)
def test_the_first_turn_after_load_binds_with_an_id_and_its_reply_renders(_stack):  # noqa: F811
    from playwright.sync_api import sync_playwright

    _session(_stack, "orw1773-first-turn")
    STUB.script.clear()
    say, reply = "First line after load.", "First reply, bound-one."
    up, down = [], []
    with sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context()

        def socket(ws):
            server = ws.connect_to_server()

            def on_up(msg):
                up.append(json.loads(msg))
                server.send(msg)

            def on_down(msg):
                down.append(json.loads(msg))
                ws.send(msg)

            ws.on_message(on_up)
            server.on_message(on_down)

        ctx.route_web_socket("**/api/ws/session*", socket)
        page = _open(browser, _stack, ctx)
        # The window has no chat id for a moment and a game change fires (what the live run hit one second after load).
        page.evaluate("""() => {
            const sm = window.sessionModule, real = sm.getCurrentSessionId;
            sm.getCurrentSessionId = () => null;
            window.dispatchEvent(new CustomEvent('orwell:gamechanged'));
            setTimeout(() => { sm.getCurrentSessionId = real; }, 300);
        }""")
        page.wait_for_timeout(1500)
        STUB.script.append({"deltas": [reply], "delay": 0})
        _send(page, say, len(STUB.script))
        _wait_settled(page, reply)
        browser.close()
    empty_binds = [f for f in up if f.get("t") in ("bind", "hello") and not (f.get("d") or {}).get("perTabId")]
    assert not empty_binds, f"a bind/hello went up with no chat id: {empty_binds}"
    refused = [f for f in down if f.get("t") == "error" and (f.get("d") or {}).get("code") == "bad-request"]
    assert not refused, f"the server refused a frame bad-request: {refused}"
