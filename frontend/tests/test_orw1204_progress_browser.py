"""ORW-1204: the shared status component (orwellProgress.js) and its live-turn wire (orwellProgressWire.js), in a real Chromium.

Harness mirrors test_893_sheet_browser.py: a tiny static server over frontend/static, a page with a composer and a FAKE `OrwellWs`
(the real socket needs an engine). One test class per wait: normal, slow, error, restart (+ queued, cast stage, a11y).
"""
import functools
import http.server
import socketserver
import threading
import os

import pytest


FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(FRONTEND, "static")

_HARNESS = """
<!doctype html><html><head><meta charset="utf-8"></head><body data-game-build="1">
<div id="chat-history"></div>
<form id="chat-form"><textarea id="message">hello house</textarea><button type="submit" class="send-btn" data-mode="send">Send</button></form>
<script>
  window.sent = 0; window.handlers = []; window.reconnecting = false; window.sendMode = 'ok';
  document.querySelector('.send-btn').addEventListener('click', function (e) { e.preventDefault(); window.sent += 1; window.OrwellWs.sendTurnWhenLive({}); });
  window.OrwellWs = {
    onFrame: function (ch, fn) { window.handlers.push(fn); },
    isReconnecting: function () { return window.reconnecting; },
    sendTurn: function () { return Promise.resolve(true); },
    sendTurnWhenLive: function () {
      if (window.sendMode === 'fail') return Promise.reject(Object.assign(new Error('x'), { code: 'ws-unavailable' }));
      if (window.sendMode === 'acktimeout') return Promise.reject(Object.assign(new Error('x'), { code: 'ws-ack-timeout' }));
      if (window.sendMode === 'pending') return new Promise(function () {});
      return Promise.resolve(true);
    }
  };
  window.frame = function (d) { window.handlers.forEach(function (h) { h({ t: 'event', ch: 'chat', d: d }); }); };
</script>
<script src="/js/orwellProgress.js"></script>
<script>OrwellProgress.create({ id: 'turn', host: 'default', label: 'Sending...', slowMs: 700 });</script>
<script src="/js/orwellProgressWire.js"></script>
</body></html>
"""

STATUS = ".op-status"


@pytest.fixture(scope="module")
def _server():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=STATIC)
    handler.log_message = lambda *a, **k: None

    class _Q(socketserver.TCPServer):
        allow_reuse_address = True

    httpd = _Q(("127.0.0.1", 0), handler)  # ORW-1605: the kernel picks the port at bind (no look-up-then-rebind race)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()


@pytest.fixture()
def page(_server):
    from _chromium import chromium_path
    path = chromium_path()
    if not path:
        pytest.skip("chromium unavailable")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=path, args=["--no-sandbox"])
        pg = b.new_page(viewport={"width": 390, "height": 844})
        pg.route("**/harness.html", lambda r: r.fulfill(status=200, content_type="text/html", body=_HARNESS))
        pg.goto(_server + "/harness.html")
        yield pg
        b.close()


def _text(pg):
    return pg.evaluate("() => { const e = document.querySelector('.op-status'); return e ? e.textContent : null; }")


def _state(pg):
    return pg.evaluate("() => { const e = document.querySelector('.op-status'); return e ? e.getAttribute('data-state') : null; }")


# ── normal ──────────────────────────────────────────────────────────────────
def test_send_shows_a_working_state_within_300ms_then_the_stage_then_clears(page):
    t = page.evaluate("""() => { const t0 = performance.now(); document.querySelector('.send-btn').click();
        const e = document.querySelector('.op-status'); return { dt: performance.now() - t0, text: e && e.textContent }; }""")
    assert t["text"] and "Sending" in t["text"] and t["dt"] < 300
    page.wait_for_function("() => document.querySelector('.op-status').textContent.includes('Waiting for the house')")
    page.evaluate("() => frame({ type: 'stage', v: 1, job: 'turn', stage: 'thinking', label: 'The house is reacting', state: 'running' })")
    assert "The house is reacting" in _text(page) and _state(page) == "stage"
    page.evaluate("() => frame({ delta: 'Hello', thinking: false })")
    assert page.query_selector(STATUS) is None


def test_stage_event_with_counts_reads_building_your_cast_9_of_15(page):
    page.evaluate("() => { const c = OrwellProgress.create({ id: 'cast', host: 'default' }); OrwellProgress.fromEvent(c, { type: 'stage', v: 1, job: 'cast', stage: 'authoring', label: 'Building your cast', n: 9, of: 15 }); }")
    assert "Building your cast 9/15" in _text(page)
    page.evaluate("() => OrwellProgress.fromEvent(OrwellProgress.get('cast'), { type: 'stage', stage: 'faces', state: 'done' })")
    assert page.query_selector(STATUS) is None


def test_malformed_events_are_ignored(page):
    assert page.evaluate("() => OrwellProgress.fromEvent(OrwellProgress.create({ id: 'z', host: 'default' }), { type: 'status', stage: 'x' })") is False


def test_a11y_polite_status_and_assertive_error(page):
    page.evaluate("() => document.querySelector('.send-btn').click()")
    e = page.query_selector(STATUS)
    assert e.get_attribute("role") == "status" and e.get_attribute("aria-live") == "polite"
    page.evaluate("() => OrwellProgress.get('turn').fail('Boom')")
    e = page.query_selector(STATUS)
    assert e.get_attribute("role") == "alert" and e.get_attribute("aria-live") == "assertive"


# ── slow ────────────────────────────────────────────────────────────────────
def test_slow_turn_says_taking_longer_and_offers_a_button(page):
    page.evaluate("() => { sendMode = 'pending'; document.querySelector('.send-btn').click(); }")
    page.wait_for_function("() => document.querySelector('.op-status').getAttribute('data-state') === 'slow'", timeout=3000)
    assert "taking longer" in _text(page).lower()
    assert page.query_selector(".op-status [data-op-retry]") is not None


def test_slow_limit_restarts_on_new_progress(page):
    page.evaluate("() => { sendMode = 'pending'; document.querySelector('.send-btn').click(); }")
    for n in range(1, 4):
        page.wait_for_timeout(400)
        page.evaluate("(n) => frame({ type: 'stage', v: 1, job: 'turn', stage: 'writing', label: 'Writing the scene', n: n, of: 9 })", n)
    assert _state(page) == "stage"  # 1.2 s of wall time, never 700 ms without progress


# ── error ───────────────────────────────────────────────────────────────────
def test_failed_send_shows_a_plain_error_and_retry_resends(page):
    page.evaluate("() => { sendMode = 'fail'; document.querySelector('.send-btn').click(); }")
    page.wait_for_function("() => document.querySelector('.op-status').getAttribute('data-state') === 'error'")
    assert "didn't go through" in _text(page)
    page.evaluate("() => { sendMode = 'ok'; }")
    page.click(".op-status [data-op-retry]")
    assert page.evaluate("() => sent") == 2


def test_server_error_frame_shows_error_with_retry(page):
    page.evaluate("() => { sendMode = 'pending'; document.querySelector('.send-btn').click(); frame({ event: 'error', message: 'The narrator timed out.' }); }")
    assert _state(page) == "error" and "narrator timed out" in _text(page)
    assert page.query_selector(".op-status [data-op-retry]") is not None


def test_stage_error_event_is_an_error_not_a_spinner(page):
    page.evaluate("() => { sendMode = 'pending'; document.querySelector('.send-btn').click(); frame({ type: 'stage', v: 1, job: 'turn', stage: 'thinking', state: 'error', message: 'Recap failed.' }); }")
    assert _state(page) == "error" and "Recap failed." in _text(page)


def test_unaccepted_message_shows_as_queued_not_lost(page):
    page.evaluate("() => { sendMode = 'acktimeout'; document.querySelector('.send-btn').click(); }")
    page.wait_for_function("() => document.querySelector('.op-status').getAttribute('data-state') === 'queued'")
    assert "not confirmed" in _text(page)


def test_run_helper_error_has_retry_that_reruns(page):
    page.evaluate("""() => { window.n = 0; window.p = OrwellProgress.run(() => { n += 1; return n === 1 ? Promise.reject(new Error('x')) : Promise.resolve(1); }, { id: 'job', host: 'default', label: 'Loading...' }).catch(() => {}); }""")
    page.wait_for_function("() => document.querySelector('.op-status').getAttribute('data-state') === 'error'")
    page.click(".op-status [data-op-retry]")
    page.wait_for_function("() => !document.querySelector('.op-status')")
    assert page.evaluate("() => n") == 2


# ── restart / reconnect ─────────────────────────────────────────────────────
def test_socket_drop_shows_reconnecting_then_resumes(page):
    page.evaluate("() => { sendMode = 'pending'; document.querySelector('.send-btn').click(); reconnecting = true; }")
    page.wait_for_function("() => document.querySelector('.op-status').getAttribute('data-state') === 'reconnecting'", timeout=3000)
    assert "Reconnecting" in _text(page)
    page.evaluate("() => { reconnecting = false; }")
    page.wait_for_function("() => document.querySelector('.op-status').getAttribute('data-state') !== 'reconnecting'", timeout=3000)
    assert "Reconnecting" not in _text(page)


def test_restart_that_lost_the_run_ends_in_an_error_with_retry(page):
    page.evaluate("() => { sendMode = 'pending'; document.querySelector('.send-btn').click(); window.dispatchEvent(new CustomEvent('orwell:ws-resync', { detail: {} })); }")
    assert _state(page) == "error" and "restarted" in _text(page)
    assert page.query_selector(".op-status [data-op-retry]") is not None


def test_browser_offline_event_is_a_reconnect(page):
    page.evaluate("() => { sendMode = 'pending'; document.querySelector('.send-btn').click(); window.dispatchEvent(new Event('offline')); }")
    assert _state(page) == "reconnecting"
    page.evaluate("() => window.dispatchEvent(new Event('online'))")
    assert _state(page) != "reconnecting"


# ── queued in the outbox (offline, or sent while a turn is in flight) ───────
def test_outbox_held_message_shows_as_queued_in_the_shared_status_then_clears(page):
    page.evaluate("() => window.dispatchEvent(new CustomEvent('orwell:outbox-changed', { detail: { count: 1, offline: true } }))")
    assert _state(page) == "queued" and "connection is back" in _text(page)
    page.evaluate("() => window.dispatchEvent(new CustomEvent('orwell:outbox-changed', { detail: { count: 2, offline: false } }))")
    assert _state(page) == "queued" and "2 messages" in _text(page) and "turn finishes" in _text(page)
    page.evaluate("() => window.dispatchEvent(new CustomEvent('orwell:outbox-changed', { detail: { count: 0, offline: false } }))")
    assert _text(page) is None
