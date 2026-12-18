"""ORW-191 - the GOLDEN FLOWS of today's UI, recorded before the front-end rebuild (React + TypeScript + Vite).

The point is a rebuild acceptance suite: every flow here drives the page through the DOM CONTRACT ONLY (element ids / classes / visible text and the browser's own online-offline switch). It never touches
`window.chatModule`, module internals or source text, so the same file can be pointed at the new front end unchanged; if a flow needs a different hook, the rebuild must provide the contract hook in
docs/FE-GOLDEN-FLOWS.md, not rewrite the flow. Real engine + real FE + the scripted stub narrator + a real Chromium (the shared `_stack` fixture); needs the built engine bundle + chromium (skips cleanly without;
the A41 guard turns that skip red in CI). No model, no money. Roles only.

Flows: (1) send a message (2) stream a reply and settle (3) reload restores the transcript once, in order (4) reload with a queued (offline) message delivers it exactly once (5) a second window mirrors both
the earlier transcript and a new turn without a reload. Confirming a decision card is the sixth golden flow; it is pinned by tests/test_0025_secret_veto_card_e2e.py and tests/test_n12_decision_submit_timeout.py
(real pages, card contract in the doc) rather than duplicated here.
"""
from __future__ import annotations

import pytest

from test_m0_3_midgen_join import STUB, _stack  # noqa: F401  (the shared real-stack fixture)
from test_p0h_day1_clock_e2e import _session

pytestmark = pytest.mark.browser

# The DOM contract these flows rely on (mirrored in docs/FE-GOLDEN-FLOWS.md).
COMPOSER = "#message"
USER_BUBBLE = "#chat-history .msg.msg-user"
AI_BUBBLE = "#chat-history .msg.msg-ai"
FOOTER_ACTION = ".msg-footer button"


_T0 = [0.0]
_STACK: dict = {}
_LAPS: list = []
_CONSOLE: list = []


def _lap(what):
    """ORW-1427: one timestamped line per phase (pytest shows it on a failure), so a slow CI run says where its time went."""
    import time
    now = time.time()
    if not _T0[0]:
        _T0[0] = now
    line = f"+{now - _T0[0]:6.1f}s {what}"
    _LAPS.append(line)
    print(f"[golden-lap] {line}", flush=True)


def _diag(page):
    """What the page and the stub look like at a stall: the outbox, the stream flag, the last bubbles and the stub's own request tail."""
    try:
        pg = page.evaluate(
            """() => ({online: navigator.onLine, composer: (document.querySelector('#message')||{}).value, cdis: (document.querySelector('#message')||{}).disabled, ro: (document.querySelector('#message')||{}).readOnly,
              active: (document.activeElement && (document.activeElement.id || document.activeElement.tagName)), sendMode: (document.querySelector('.send-btn')||{dataset:{}}).dataset.mode, bodyCls: document.body.className.slice(0, 120),
              atComposer: (() => { const m = document.querySelector('#message'); if (!m) return null; const r = m.getBoundingClientRect(); const t = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return t && (t.id || t.className || t.tagName); })(),
              ws: window.OrwellWs ? [window.OrwellWs.mode && window.OrwellWs.mode(), window.OrwellWs.lastFallback && window.OrwellWs.lastFallback()] : null, gate: !!(window._orwellChatGate && window._orwellChatGate.blocked && window._orwellChatGate.blocked()), outboxN: (window.chatModule && window.chatModule._sendOutbox || []).length, stream: !!(window.chatModule && window.chatModule.hasActiveStream && window.chatModule.hasActiveStream()),
              outbox: Object.keys(sessionStorage).filter(k => /outbox|queue|pending/i.test(k)).map(k => k + '=' + String(sessionStorage.getItem(k)).slice(0, 160)),
              last: Array.from(document.querySelectorAll('#chat-history .msg')).slice(-3).map(e => e.className.replace(/\\s+/g, '.') + ':' + (e.textContent||'').replace(/\\s+/g, ' ').slice(0, 50))})""")
    except Exception as e:  # noqa: BLE001
        pg = f"page diag failed: {e}"
    try:
        reqs = [(bool(r.get("stream")), bool(r.get("tools")), str((r.get("messages") or [{}])[-1].get("content"))[:40]) for r in STUB.requests[-4:]]
        st = f"stub script={len(STUB.script)} requests={len(STUB.requests)} tail={reqs}"
    except Exception as e:  # noqa: BLE001
        st = f"stub diag failed: {e}"
    try:
        with open(_STACK["fe_log"], encoding="utf-8", errors="replace") as fh:
            tail = [ln.strip()[:170] for ln in fh.read().splitlines() if "agent-run" in ln or "queued" in ln or "ORW-1222" in ln or "house-entry" in ln or "authoring" in ln.lower()][-14:]
    except Exception as e:  # noqa: BLE001
        tail = [f"fe log unreadable: {e}"]
    return f"{pg} | {st} | console={_CONSOLE[-12:]} | fe-log agent-run tail={tail}"


def _launch(pw):
    try:
        return pw.chromium.launch()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"chromium unavailable: {e}")


def _texts(page, selector):
    return page.evaluate(
        "(sel) => Array.from(document.querySelectorAll(sel)).filter(e => e.style.display !== 'none')"
        ".map(e => (e.textContent || '').replace(/\\s+/g, ' ').trim())", selector)


def _count_containing(page, selector, needle):
    return sum(1 for t in _texts(page, selector) if needle in t)


def _open(browser, stack, ctx=None):
    page = (ctx or browser.new_context()).new_page()
    _CONSOLE.clear()
    page.on("console", lambda m: _CONSOLE.append(f"{m.type}: {m.text[:160]}"))
    page.on("pageerror", lambda e: _CONSOLE.append(f"pageerror: {str(e)[:200]}"))
    page.goto(stack["fe"] + "/", wait_until="load")
    # ORW-865: a loaded runner (a merge-queue run with the browser shards side by side) did not enable the composer within 20 s; the same test then passed on its rerun. It is a signal wait, so a longer
    # cap costs a passing run nothing and only a page that never enables still fails (after 60 s, not 20 s).
    page.wait_for_function(f"() => {{ const m = document.querySelector('{COMPOSER}'); return !!m && !m.disabled; }}", timeout=60000)
    return page


def _send(page, text, expect_consumed_from=None):
    _lap(f"send start {text[:24]!r}")
    """A deterministic send (the A58/ORW-251g pattern): wait for an enabled composer, type, Enter, and - when the caller says how long the stub script was - confirm the narrator CONSUMED the turn,
    retrying (up to 3 attempts) if the send never reached the server. 'The bubble appeared' is not proof: the optimistic bubble shows even when the request never leaves the page."""
    for _attempt in (1, 2, 3):
        page.wait_for_function(f"() => {{ const m = document.querySelector('{COMPOSER}'); return !!m && !m.disabled; }}", timeout=20000)
        page.click(COMPOSER)
        page.fill(COMPOSER, text)
        page.keyboard.press("Enter")
        if expect_consumed_from is None or _wait_consumed(expect_consumed_from, timeout_s=12):
            _lap(f"send consumed {text[:24]!r}")
            return
        # ORW-1427: wait on the turn-consumed signal itself, never on a send count. Once the page has accepted the send (the composer cleared, or a stream is active) the turn is
        # on its way; resending would double it, so keep waiting for the event (the ceiling only bounds a hang). Resend only when the send never left the composer.
        accepted = page.evaluate(
            "([sel, t]) => { const m = document.querySelector(sel); const sent = !m || m.value === ''; const stream = !!(window.chatModule && window.chatModule.hasActiveStream && window.chatModule.hasActiveStream());"
            " const bubble = Array.from(document.querySelectorAll('#chat-history .msg.msg-user')).some(e => (e.textContent||'').includes(t)); return sent || stream || bubble; }",
            [COMPOSER, text])
        _lap(f"send not consumed in 12 s (accepted={accepted})")
        _lap("  diag " + _diag(page))
        if accepted and _wait_consumed(expect_consumed_from, timeout_s=110):
            _lap(f"send consumed late {text[:24]!r}")
            return
    # ORW-1427: say WHY in the failure itself (the captured laps are not in the CI summary): the last laps and the page and stub state at the stall.
    raise AssertionError(f"the narrator never consumed the turn after 3 sends: {text!r}; laps={_LAPS[-6:]}; now={_diag(page)}")


def _wait_settled(page, reply_text):
    """The golden 'settled' signal: the reply text is in an assistant bubble AND its footer actions exist."""
    try:
        page.wait_for_function(
            """([sel, foot, needle]) => Array.from(document.querySelectorAll(sel)).some(e =>
                (e.textContent || '').includes(needle) && e.querySelectorAll(foot).length > 0)""",
            arg=[AI_BUBBLE, FOOTER_ACTION, reply_text], timeout=120000)  # ORW-414: ends on the event; the ceiling only bounds a hang
    except Exception:
        diag = page.evaluate("() => Array.from(document.querySelectorAll('#chat-history .msg')).slice(-4).map(e => e.className + ' | footer=' + e.querySelectorAll('.msg-footer button').length + ' | ' + (e.textContent||'').replace(/\\s+/g,' ').slice(0,90))")
        raise AssertionError(f"the reply {reply_text!r} never settled: {diag}")


def _expect_once(page, pairs, what, timeout_s=20):
    """Each (selector, needle) shows EXACTLY once, and stays so for a short hold. A transient doubled bubble while a reload/mirror repaints is tolerated; one that does not converge fails."""
    import time
    end = time.time() + timeout_s
    stable_since = None
    last = None
    while time.time() < end:
        last = [_count_containing(page, sel, needle) for sel, needle in pairs]
        if all(c == 1 for c in last):
            stable_since = stable_since or time.time()
            if time.time() - stable_since >= 0.8:
                return
        else:
            stable_since = None
        page.wait_for_timeout(150)
    raise AssertionError(f"{what}: counts never converged to exactly once: {last} for {pairs}")


def _wait_consumed(n_before, timeout_s=30):
    import time
    end = time.time() + timeout_s
    while time.time() < end:
        if len(STUB.script) < n_before:
            return True
        time.sleep(0.15)
    return False


# ORW-293c: no automatic rerun. Every framed turn lands in the module stack's ONE canonical session, and this test asserts "exactly one" of fixed texts, so a rerun
# after a failed first attempt sees attempt 1's rows and fails for an unrelated reason (the CI "shown 2 times" artifact), hiding the real first failure.
@pytest.mark.flaky(reruns=0)
def test_golden_send_stream_reload_offline_queue_and_mirror(_stack):  # noqa: F811
    from playwright.sync_api import sync_playwright

    _T0[0] = 0.0
    _LAPS.clear()
    _STACK.clear()
    _STACK.update(_stack)
    _session(_stack, "orw191-golden")
    say1, reply1 = "Golden flow one: look around the kitchen.", "The kitchen hums with golden-one."
    say2, reply2 = "Golden flow two: queued while offline.", "A queued line lands as golden-two."
    say3, reply3 = "Golden flow three: from the first window.", "The mirror shows golden-three."
    with sync_playwright() as pw:
        browser = _launch(pw)
        ctx_a = browser.new_context()
        page = _open(browser, _stack, ctx_a)
        _lap('page A open')

        # (1) send  +  (2) stream and settle
        STUB.script.append({"deltas": ["The kitchen hums ", "with golden-one."], "delay": 0.2})
        n0 = len(STUB.script)
        _send(page, say1, n0)
        page.wait_for_function(
            "([sel, t]) => Array.from(document.querySelectorAll(sel)).some(e => (e.textContent||'').includes(t))",
            arg=[USER_BUBBLE, say1], timeout=15000)
        assert page.input_value(COMPOSER) == "", "the composer clears once a message is sent"
        _wait_settled(page, reply1)
        _lap('turn 1 settled')
        _expect_once(page, [(USER_BUBBLE, say1), (AI_BUBBLE, reply1)], "after the live turn")

        # (3) reload restores the transcript once, user before assistant
        page.reload(wait_until="load")
        _lap('reload')
        page.wait_for_function(
            "([sel, t]) => Array.from(document.querySelectorAll(sel)).some(e => (e.textContent||'').includes(t))",
            arg=[AI_BUBBLE, reply1], timeout=30000)
        _expect_once(page, [(USER_BUBBLE, say1), (AI_BUBBLE, reply1)], "after reload")
        order = page.evaluate(
            """([u, a, tu, ta]) => { const box = document.getElementById('chat-history'); const all = Array.from(box.querySelectorAll('.msg'));
              const iu = all.findIndex(e => e.matches('.msg-user') && e.textContent.includes(tu)); const ia = all.findIndex(e => e.matches('.msg-ai') && e.textContent.includes(ta));
              return [iu, ia]; }""", [USER_BUBBLE, AI_BUBBLE, say1, reply1])
        assert 0 <= order[0] < order[1], f"the restored transcript keeps the order (user then reply): {order}"

        # (4) a message queued while OFFLINE survives a reload and is delivered exactly once
        STUB.script.append({"deltas": ["A queued line ", "lands as golden-two."], "delay": 0})
        n1 = len(STUB.script)
        ctx_a.set_offline(True)
        _send(page, say2)
        page.wait_for_function(
            "([sel, t]) => Array.from(document.querySelectorAll(sel)).some(e => (e.textContent||'').includes(t))",
            arg=[USER_BUBBLE, say2], timeout=10000)
        assert len(STUB.script) == n1, "nothing is delivered while the browser is offline"
        ctx_a.set_offline(False)
        page.reload(wait_until="load")
        _lap('reload')
        _wait_settled(page, reply2)
        _lap('turn 2 settled')
        _expect_once(page, [(USER_BUBBLE, say2), (AI_BUBBLE, reply2)], "queued message after reload + reconnect")
        assert len(STUB.script) == n1 - 1, "the queued message was delivered to the narrator exactly once"

        # (5) a second window mirrors the transcript, then a new turn from window A shows up in B live
        page_b = _open(browser, _stack)
        _lap('window B open')
        # window B converges: wait for the WHOLE earlier transcript (history paints in steps), then count
        for sel, needle in ((USER_BUBBLE, say1), (AI_BUBBLE, reply1), (USER_BUBBLE, say2), (AI_BUBBLE, reply2)):
            page_b.wait_for_function(
                "([sel, t]) => Array.from(document.querySelectorAll(sel)).some(e => (e.textContent||'').includes(t))",
                arg=[sel, needle], timeout=30000)
        _expect_once(page_b, [(USER_BUBBLE, say1), (USER_BUBBLE, say2), (AI_BUBBLE, reply1), (AI_BUBBLE, reply2)], "window B mirrors the earlier transcript")
        _lap('window B converged')
        _lap("  diag before turn three " + _diag(page))
        STUB.script.append({"deltas": ["The mirror shows ", "golden-three."], "delay": 0.1})
        n2 = len(STUB.script)
        _send(page, say3, n2)
        try:
            _wait_settled(page, reply3)
            _lap('turn 3 settled')
        except Exception:
            diag = page.evaluate("() => Array.from(document.querySelectorAll('#chat-history .msg')).slice(-4).map(e => e.className + ' | ' + (e.textContent||'').replace(/\\s+/g,' ').slice(0,90))")
            raise AssertionError(f"window A never settled turn three: stub_left={len(STUB.script)}/{n2} last={diag}")
        page_b.wait_for_function(
            "([sel, t]) => Array.from(document.querySelectorAll(sel)).some(e => (e.textContent||'').includes(t))",
            arg=[AI_BUBBLE, reply3], timeout=40000)
        _expect_once(page_b, [(USER_BUBBLE, say3), (AI_BUBBLE, reply3)], "window B shows the new turn once")
        import warnings
        warnings.warn("golden-flow laps (ORW-1427): " + " | ".join(_LAPS))  # always shown in the CI warnings summary, so a passing run still says where its time goes
        browser.close()
