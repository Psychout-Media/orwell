"""ORW-139 - an empty Production bubble must never appear above the narrator's reply (casting interview, prod).

The server produced no empty round, so the page made the bubble. The DOM contract only: send a turn whose first round ends in a tool call (the common casting shape), optionally with a mid-stream
history/session refresh, and sample EVERY DOM mutation: at no instant may a visible empty `.msg-ai` bubble exist while the turn runs or after it settles, and the turn ends with exactly one reply bubble.
Real engine + FE + scripted stub narrator + Chromium; no model, no money.
"""
from __future__ import annotations

import json

import pytest

from test_m0_3_midgen_join import STUB, _stack  # noqa: F401
from test_p0h_day1_clock_e2e import _session
from test_orw191_golden_flows import AI_BUBBLE, _launch, _open, _send, _wait_settled, _count_containing

pytestmark = pytest.mark.browser

# Installed before the send: records the first moment any visible, textless, non-streaming-spinner .msg-ai exists (empty = no text and no child other than role/body shell).
_SAMPLER = """() => {
  window.__empties = [];
  const probe = (why) => {
    document.querySelectorAll('#chat-history .msg.msg-ai').forEach(e => {
      if (e.style.display === 'none') return;
      const body = e.querySelector('.body');
      const txt = ((body ? body.textContent : e.textContent) || '').replace(/\\s+/g, '');
      const hasThread = !!e.querySelector('.agent-thread-node, .thinking, details, .agent-thinking-dots, .typing, .spinner');
      if (!txt && !hasThread) window.__empties.push({why, cls: e.className, html: e.outerHTML.slice(0, 300), t: Math.round(performance.now())});
    });
  };
  new MutationObserver(() => { window.__lastMut = performance.now(); probe('mut'); }).observe(document.getElementById('chat-history'), {childList: true, subtree: true, characterData: true, attributes: true});
  setInterval(() => probe('tick'), 25);
}"""


def _run(_stack, tag, script, reply, refresh):
    from playwright.sync_api import sync_playwright
    _session(_stack, tag)
    with sync_playwright() as pw:
        browser = _launch(pw)
        page = _open(browser, _stack)
        # ORW-293b diagnostics: if the reply count is ever wrong, the failure message carries the server's own history rows (every send and reply of the shared session) and the page console.
        diag = {"console": []}
        page.on("console", lambda m: diag["console"].append(m.text[:200]))
        page.evaluate(_SAMPLER)
        STUB.script.extend(script)
        n0 = len(STUB.script) + 0
        if refresh:
            page.evaluate("""() => { window.__poke = setInterval(() => { fetch('/api/sessions').catch(()=>{}); }, 30); }""")
        _send(page, f"Interview line for {tag}.", n0)
        if refresh:
            # mid-stream session-list refresh + history reselect, the way the sidebar does
            for _ in range(6):
                page.evaluate("() => { try { const a = document.querySelector('.list-item.active-session'); if (a) a.click(); } catch (e) {} }")
                page.wait_for_timeout(120)
        try:
            _wait_settled(page, reply)
        except AssertionError as e:
            # ORW-293d: a reply that never settles is the REAL flake (CI 09:5x on #2534: the new user line shown, no assistant bubble at all after 40 s). Say what the page and the
            # server think, so the next red names the cause instead of just the DOM tail: socket/lock state in the page, the server's own history rows, and its stream status.
            page_state = page.evaluate("""() => { const cm = window.chatModule, sm = window.sessionModule, ws = window.OrwellWs;
              const cur = sm && sm.getCurrentSessionId && sm.getCurrentSessionId();
              return { current: cur, hasActiveStream: !!(cm && cm.hasActiveStream && cm.hasActiveStream(cur)),
                       ws: ws ? { mode: ws.mode && ws.mode(), active: ws.isActive && ws.isActive(), chatSubscribed: ws.isChatSubscribed && ws.isChatSubscribed(),
                                  canonical: ws.canonicalId && ws.canonicalId(), lastRunId: ws.lastRunId && ws.lastRunId() } : null,
                       aiBubbles: document.querySelectorAll('#chat-history .msg-ai').length, holders: document.querySelectorAll('#chat-history .msg-ai.streaming').length }; }""")
            server = {}
            try:
                import json as _json, urllib.request as _ur
                sid = page_state.get("current")
                with _ur.urlopen(f"{_stack['fe']}/api/history/{sid}", timeout=15) as r:
                    body = _json.loads(r.read() or b"{}")
                rows = body if isinstance(body, list) else (body.get("messages") or body.get("history") or [])
                server["rows"] = [{"role": m.get("role"), "text": str(m.get("content", ""))[:50]} for m in rows if isinstance(m, dict)][-8:]
                with _ur.urlopen(f"{_stack['fe']}/api/chat/stream_status/{sid}", timeout=15) as r:
                    server["stream_status"] = _json.loads(r.read() or b"{}")
            except Exception as ex:  # diagnostics must never mask the real failure
                server["error"] = type(ex).__name__
            try:  # which requests the stub saw, and whether each streamed with tools (only those take a scripted entry)
                stub_reqs = [(bool(r.get("stream")), bool(r.get("tools")), str((r.get("messages") or [{}])[-1].get("content"))[:60]) for r in STUB.requests[-8:]]
            except Exception:  # noqa: BLE001
                stub_reqs = "unavailable"
            raise AssertionError(f"{e}\nSTUBREQ left={len(STUB.script)} tail={stub_reqs}\nDIAG page: {page_state}\nDIAG server: {server}\nDIAG console (last 25): {diag['console'][-25:]}")
        # ORW-414: settled means the chat DOM has been quiet for 0.6 s (the page's own signal), not a fixed 1.2 s that a loaded runner can outrun with a late mutation; capped so a page that never goes quiet still reaches the asserts.
        try:
            page.wait_for_function("() => performance.now() - (window.__lastMut || 0) > 600", timeout=15000)
        except Exception:
            pass
        empties = page.evaluate("() => window.__empties")
        n_reply = _count_containing(page, AI_BUBBLE, reply)
        dump = page.evaluate("([sel, t]) => Array.from(document.querySelectorAll(sel)).filter(e => (e.textContent||'').includes(t)).map(e => ({cls: e.className, id: e.id, data: Object.assign({}, e.dataset), parent: e.parentElement && e.parentElement.id, html: e.outerHTML.slice(0, 260)}))", [AI_BUBBLE, reply])
        total_ai = page.evaluate("() => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).filter(e => e.style.display !== 'none').length")
        try:
            import json as _json, urllib.request as _ur
            sid = page.evaluate("() => window.sessionModule && window.sessionModule.getCurrentSessionId && window.sessionModule.getCurrentSessionId()")
            with _ur.urlopen(f"{_stack['fe']}/api/history/{sid}", timeout=15) as r:
                body = _json.loads(r.read() or b"{}")
            rows = body if isinstance(body, list) else (body.get("messages") or body.get("history") or [])
            diag["rows"] = [{"role": m.get("role"), "seq": (m.get("metadata") or {}).get("seq"), "cid": (m.get("metadata") or {}).get("client_msg_id"),
                             "text": str(m.get("content", ""))[:60]} for m in rows if isinstance(m, dict)]
        except Exception as e:  # diagnostics must never mask the real assertion
            diag["rows"] = f"unavailable: {type(e).__name__}"
        browser.close()
    assert not empties, f"an empty .msg-ai bubble existed during the turn: {empties[:3]}"
    assert n_reply == 1, f"reply shown {n_reply} times: {dump}\nDIAG history rows (user sends and replies of the whole shared session): {diag.get('rows')}\nDIAG console (last 25): {diag['console'][-25:]}"
    return total_ai


# ORW-293c: NO automatic rerun for this test. Every framed turn lands in the module stack's ONE canonical session, so a rerun after a failed first attempt re-sent the
# same line into a session that already held attempt 1's reply; with identical reply text the page then showed it "2 times" and the rerun failed for a reason that had
# nothing to do with the real flake (the CI "reply shown 2 times" reports, seq 3 and seq 5, were that artifact). The reply is also unique per attempt now, so a count of 1
# means exactly this attempt's reply. With the rerun off, the FIRST failure (whatever it really is) is what CI prints.
@pytest.mark.flaky(reruns=0)
@pytest.mark.parametrize("refresh", [False, True])
def test_tool_first_round_no_empty_bubble(_stack, refresh):  # noqa: F811
    import uuid
    tag = f"refresh{int(refresh)}-{uuid.uuid4().hex[:6]}"
    reply = f"You glance around the room, {tag}."
    line_tag = f"orw139-tool-{tag}"  # the player line is "Interview line for <this>.", unique to this attempt
    # ORW-1697: both entries are taken only by a request that holds this attempt's own line, so a stray streaming-with-tools request cannot use one up (CI run 50165577688 showed "Understood.").
    script = [{"tool_calls": [{"name": "whereabouts", "args": {}}], "match": line_tag}, {"deltas": ["You glance ", f"around the room, {tag}."], "delay": 0.25, "match": line_tag}]
    _run(_stack, line_tag, script, reply, refresh)


def test_a_scripted_entry_with_a_match_is_taken_only_by_a_request_that_holds_it():
    """ORW-1697: a stray streaming-with-tools request cannot use up this turn's scripted reply."""
    from test_m0_3_midgen_join import _StubState
    st = _StubState()
    st.script.extend([{"deltas": ["a"], "match": "line-A"}, {"deltas": ["b"]}])
    stray = {"messages": [{"role": "user", "content": "something else"}]}
    mine = {"messages": [{"role": "user", "content": "Interview line for line-A."}]}
    assert st.pop(stray) == {"deltas": ["b"]}  # the unmatched entry is the only one a stray request may take
    assert st.pop(stray) is None  # the matched one stays for its own turn
    assert st.pop(mine) == {"deltas": ["a"], "match": "line-A"}
