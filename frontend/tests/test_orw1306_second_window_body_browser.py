"""ORW-1306 (PR 3, browser gate): a reply held until checked keeps its node through the settle, in every window.

Kevin's ruling (2026-12-01): during a game turn the reply is held server-side until checked and delivered whole; no replace-on-screen event. The server sends
`held_end` and then ONE delta with the whole reply. Before this PR the settle swapped that bubble for a new one in both windows (the history reconcile rebuilt the
transcript and built the reply into a new element), and a multi-round ("rich") run's bubble was removed at the end of the run and only came back when the history
fetch returned: the second window showed the reply, then no reply, then the reply again. Now the reconcile builds the saved row INTO the bubble on screen.

Real engine + real FE + the scripted stub (a tool round, then the prose; the ORW-1235 GATE keeps the stream open after the prose so the reply is held while the
test arranges the windows) + a real Chromium. Each window tags the reply bubble the moment the whole delivered body is first on screen (an expando, `__orwFirst`)
and records every change of the reply's text from then on. Roles only; the reply text is a tag, never player text.

ORW-1719: the probe also records the reply's layout top from its first paint. A WebSocket turn used to send the second window no lead `user_message` frame, so the
player's line arrived only with the end-of-run history reload and was inserted above the reply (it moved down ~80 px). The second window now shows the line while
the reply is still held, once, and the reply never moves.
"""
from __future__ import annotations

import re
import threading

import pytest

from test_m0_3_midgen_join import (  # noqa: F401  (the shared real-stack fixture + the per-test fresh stub queue)
    _stack, _fresh_stub_script, _canon, _set_hold, _type_send, _wait_stub_took, STUB,
)

pytestmark = pytest.mark.browser

# Every change in the transcript is sampled. `first` is the reply bubble as it was when the whole delivered body was first on screen (`full` = the last sentence's
# tag is in it); `after` lists the reply text at every change from then on ('' = no reply on screen); `gone` counts samples where that first bubble was off the page.
_PROBE = """
window.__rb = { tag: '', full: '', first: null, after: [], gone: 0, pos0: null, pos: [] };
// ORW-1719: where the reply bubble sits in the transcript: its layout top (offsetTop, so neither scrolling nor the bubble's own entrance transform moves it; anything inserted above it does).
const posOf = (el) => { const box = document.getElementById('chat-history'); return el.offsetParent === box ? el.offsetTop : el.offsetTop - box.offsetTop; };
const rec = () => {
  const s = window.__rb; if (!s.tag) return;
  const box = document.getElementById('chat-history'); if (!box) return;
  const els = Array.from(box.querySelectorAll('.msg.msg-ai')).filter(e => (e.textContent || '').includes(s.tag));
  const text = els.map(e => ((e.querySelector('.body') || e).textContent || '').trim()).join(' | ');
  if (!s.first) {
    const whole = els.find(e => (e.textContent || '').includes(s.full));
    if (!whole) return;
    s.first = whole; whole.__orwFirst = 1;
    s.after.push(text);
    s.pos0 = posOf(whole);
    return;
  }
  if (!s.first.isConnected) s.gone += 1;
  else { const p = posOf(s.first); if (p !== s.pos0 && s.pos[s.pos.length - 1] !== p) s.pos.push(p); }
  if (s.after[s.after.length - 1] !== text) s.after.push(text);
};
document.addEventListener('DOMContentLoaded', () => {
  new MutationObserver(rec).observe(document.getElementById('chat-history') || document.body, { subtree: true, childList: true, characterData: true });
});
// ORW-1725: the runs whose end-of-run signal this page has processed (a page opened within the finished run's buffer window replays that run onto a live holder).
window.__rbDone = [];
const hookWs = () => { const ws = window.OrwellWs; if (!ws || window.__rbHooked) return; window.__rbHooked = true;
  ws.onFrame('chat', (f) => { if (f && f.d && f.d.done) window.__rbDone.push(f.d.runId); }); };
window.addEventListener('orwell:ws-ready', hookWs);
document.addEventListener('DOMContentLoaded', hookWs);
"""

_IDLE_JS = ("() => { const cm = window.chatModule, sm = window.sessionModule; const cur = sm && sm.getCurrentSessionId && sm.getCurrentSessionId();"
            " return !(cm && cm.hasActiveStream && cm.hasActiveStream(cur)); }")

# The settled reply: how many bubbles carry the tag, whether the one bubble is the node first painted, its saved id, body text, and its markup (for the parity
# with a fresh load). The markup is serialized with each element's attributes in name order (as the ORW-1720 test does): a window that learned the player's name
# at the season start (`data-ow-names`) sets that attribute later than a fresh load does, which changes only the order. The expando is not an attribute.
_STATE_BODY = """const s = window.__rb; const box = document.getElementById('chat-history');
  const ser = (n) => {
    if (n.nodeType === 3) return n.nodeValue;
    if (n.nodeType !== 1) return '';
    const attrs = Array.from(n.attributes).map(a => a.name + '="' + a.value + '"').sort().join(' ');
    return '<' + n.localName + (attrs ? ' ' + attrs : '') + '>' + Array.from(n.childNodes).map(ser).join('') + '</' + n.localName + '>';
  };
  const els = Array.from(box.querySelectorAll('.msg.msg-ai')).filter(e => (e.textContent || '').includes(tag));
  const el = els[0];
  const st = { n: els.length, same: els.length === 1 && el.__orwFirst === 1, after: s.after, gone: s.gone, pos0: s.pos0, pos: s.pos,
           db: el ? (el.dataset.dbId || '') : '', body: el ? ((el.querySelector('.body') || el).textContent || '').trim() : '',
           html: el ? ser(el) : '', footer: !!(el && el.querySelector('.msg-footer')) };"""

# ORW-1725: the read waits for the page's real settle signals instead of a fixed wait (a page under load had not got there in 500 ms):
#  - the chat channel is subscribed and, when its ack named a run, that run's end-of-run signal has been processed (a page opened within the finished run's
#    buffer window replays the run onto a live holder; until its settle removes that holder the reply is on screen twice);
#  - no live or streaming holder is left and no stream owns the session;
#  - the whole reply's bubble is saved and finalized (id, footer) and the adaptive-ink pass has run on it (`data-apca-lc`; the kept bubbles always carry it);
#  - ORW-1733: the window's roster cache (the one the chat name-link pass reads, refreshed on gamechanged) holds the engine's roster as the server serves it now, and
#    the name-link pass has run on the bubble with it (`data-ow-names`). The roster grows during a test, and a window under load could be read before its refresh landed.
# The state is read in the same evaluation that sees the signals, so nothing can change in between.
_READY_JS = """([tag, roster]) => {
  const ws = window.OrwellWs, cm = window.chatModule, sm = window.sessionModule;
  if (!ws || !ws.isChatSubscribed || !ws.isChatSubscribed()) return false;
  const run = ws.lastRunId && ws.lastRunId();
  if (run != null && !(window.__rbDone || []).includes(run)) return false;
  const cur = sm && sm.getCurrentSessionId && sm.getCurrentSessionId();
  if (cm && cm.hasActiveStream && cm.hasActiveStream(cur)) return false;
  const hist = document.getElementById('chat-history'); if (!hist) return false;
  if (hist.querySelector('.msg.msg-ai[data-live-holder], .msg.msg-ai[data-kept-live], .msg.streaming')) return false;
  const whole = Array.from(hist.querySelectorAll('.msg.msg-ai')).find(x => (x.textContent || '').includes(tag + '-01'));
  if (!whole || !whole.dataset.dbId || !whole.querySelector('.msg-footer') || !whole.hasAttribute('data-apca-lc')) return false;
  const M = window.OrwellMonogram, cards = (M && M.allCards) ? M.allCards() : [];
  const mine = cards.filter(c => c && c.id != null && c.name && String(c.name).trim()).map(c => c.id + '=' + c.name).sort().join('|');
  if (mine !== roster || whole.dataset.owNames !== roster) return false;
  """ + _STATE_BODY + """
  return st; }"""


def _norm(html):
    """The monogram avatar's SVG gradient id is a page-wide counter (`owm<n>`), so it differs between pages that rendered different numbers of bubbles."""
    return re.sub(r"owm\d+", "owm#", html or "")


def _ctx(browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    ctx.add_init_script(_PROBE)
    return ctx


def _open(ctx, fbase, canon, tag):
    page = ctx.new_page()
    page.goto(fbase + "/", wait_until="load", timeout=30000)
    page.wait_for_function("(id) => window.sessionModule && window.sessionModule.getCurrentSessionId() === id", arg=canon, timeout=30000)
    page.evaluate("(t) => { window.__rb.tag = t; window.__rb.full = t + '-01'; }", tag)
    return page


def _launch(pw):
    try:
        return pw.chromium.launch()
    except Exception as e:
        pytest.skip(f"chromium unavailable: {e}")


def _script(tag, gate, rich=True):
    """A rich run: a tool round (the narrator looks the house over), then two sentences of prose. Two sentences: the loop passes a sentence into the hold only once
    the next one has started, so the hold (and `held`) starts while the gate still keeps the stream open."""
    if rich:
        STUB.script.append({"tool_calls": [{"name": "whereabouts", "args": {}}]})
    entry = {"deltas": [f"{tag}-00 the hall goes quiet. ", f"{tag}-01 a door clicks shut."], "delay": 0, "gate": gate}
    STUB.script.append(entry)
    return entry


def _server_roster(page):
    """ORW-1733: the engine's roster as the server serves it now, keyed the way the chat name-link pass keys it (`id=name`, sorted, joined by '|'). Read through the
    page's context (its cookies) but not through the page, so a page whose own roster fetch is slow or held does not hold this read."""
    r = page.context.request.get(_origin(page) + "/api/orwell/roster", timeout=30000)
    data = r.json() if r.ok else {}
    cards = [c for c in (data.get("roster") or []) if c and c.get("id") is not None and c.get("name") and str(c["name"]).strip()]
    return "|".join(sorted(f"{c['id']}={c['name']}" for c in cards))


def _origin(page):
    m = re.match(r"^(https?://[^/]+)", page.url)
    return m.group(1) if m else ""


def _ready(page, tag, timeout=60000):
    # The engine's roster can still change while a window catches up; each try waits for the roster read just before it, and the next try reads it again.
    tries = max(1, timeout // 10000)
    for i in range(tries):
        roster = _server_roster(page)
        try:
            st = page.wait_for_function(_READY_JS, arg=[tag, roster], timeout=10000).json_value()
            break
        except Exception:
            if i == tries - 1:
                raise
    st["html"] = _norm(st["html"])
    return st


def _settle(page, tag):
    page.wait_for_function("(t) => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).some(x => (x.textContent || '').includes(t + '-01') && x.dataset.dbId"
                           " && x.querySelector('.msg-footer'))", arg=tag, timeout=60000)
    page.wait_for_function(_IDLE_JS, timeout=30000)
    page.wait_for_timeout(1500)  # any late reconcile (a state edge, the decision rail's refresh) lands inside this window and is caught by the probe
    return _ready(page, tag)


def _assert_kept(st, who, tag):
    assert st["n"] == 1, f"{who}: one reply bubble expected, got {st['n']}: {st['after'][-3:]}"
    assert st["same"], f"{who}: the reply bubble was replaced at the settle (the node first painted is gone; it was off the page in {st['gone']} samples)"
    assert st["gone"] == 0, f"{who}: the reply bubble left the page during the settle ({st['gone']} samples)"
    assert len(st["after"]) == 1, f"{who}: the reply text changed after it was first shown whole: {st['after']}"
    assert f"{tag}-00" in st["body"] and f"{tag}-01" in st["body"], f"{who}: not the whole reply: {st['body']!r}"
    assert st["footer"], f"{who}: the kept bubble was never finalized (no footer)"
    # ORW-1719: nothing is inserted above the reply after it is first shown (the second window used to get the player's own line only at the settle, ~80 px above it).
    assert st["pos"] == [], f"{who}: the reply moved after it was first shown: top {st['pos0']} then {st['pos']}"


# ORW-1719: the player's own line, as a user bubble, in a window (the sending window's optimistic bubble, or the second window's copy from the lead frame).
_USER_LINE_JS = ("(t) => Array.from(document.querySelectorAll('#chat-history .msg.msg-user')).filter(e => ((e.querySelector('.body') || e).textContent || '').includes(t)).length")


def _fresh(browser, fbase, canon, tag):
    """A window opened after the turn: what a reload renders, once it has settled. The kept bubble must be byte-identical to it."""
    page = _open(_ctx(browser), fbase, canon, tag)
    return _ready(page, tag, timeout=30000)


@pytest.mark.flaky(reruns=0)
@pytest.mark.parametrize("rich", [True, False], ids=["rich", "plain"])
def test_a_held_reply_keeps_its_node_through_the_settle_in_both_windows(_stack, rich):
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    canon = _canon(_stack)
    gate = threading.Event()
    tag = "keeprich" if rich else "keepplain"
    try:
        with sync_playwright() as pw:
            browser = _launch(pw)
            a = _open(_ctx(browser), fbase, canon, tag)
            b = _open(_ctx(browser), fbase, canon, tag)   # a second window on the same game, watching
            entry = _script(tag, gate, rich)
            line = "Wait in the hall and listen." if rich else "Wait in the hall and listen closely."
            _type_send(a, line)
            _wait_stub_took(entry)
            for p in (a, b):
                assert not p.evaluate("(t) => (document.getElementById('chat-history').textContent || '').includes(t)", tag), "part of the held reply was shown"
            # ORW-1719 (ADR 0008/0012): the second window shows the player's line when the send happens, while the reply is still held, not at the settle.
            b.wait_for_function(f"(t) => ({_USER_LINE_JS})(t) >= 1", arg=line, timeout=15000)
            assert b.evaluate(_USER_LINE_JS, line) == 1 and a.evaluate(_USER_LINE_JS, line) == 1, (
                f"the player's line is shown once per window: A={a.evaluate(_USER_LINE_JS, line)} B={b.evaluate(_USER_LINE_JS, line)}")
            gate.set()
            sa, sb = _settle(a, tag), _settle(b, tag)
            _assert_kept(sa, "sending window", tag)
            _assert_kept(sb, "second window", tag)
            assert a.evaluate(_USER_LINE_JS, line) == 1 and b.evaluate(_USER_LINE_JS, line) == 1, "the player's line is shown twice after the settle"
            assert sa["db"] and sa["db"] == sb["db"] and sa["body"] == sb["body"], f"the windows ended on different replies: A={sa['db']} {sa['body']!r} B={sb['db']} {sb['body']!r}"
            fresh = _fresh(browser, fbase, canon, tag)
            assert fresh["n"] == 1 and fresh["db"] == sa["db"], f"a fresh window reads a different reply: {fresh['db']} {fresh['body']!r}"
            assert sa["html"] == fresh["html"] and sb["html"] == fresh["html"], (
                f"the kept bubble differs from what a reload renders:\nA:     {sa['html']}\nB:     {sb['html']}\nfresh: {fresh['html']}")
            b.reload(wait_until="load", timeout=30000)   # a reload after delivery ends on the same reply
            b.wait_for_function("(id) => window.sessionModule && window.sessionModule.getCurrentSessionId() === id", arg=canon, timeout=30000)
            b.evaluate("(t) => { window.__rb.tag = t; window.__rb.full = t + '-01'; }", tag)
            sr = _settle(b, tag)
            assert sr["n"] == 1 and sr["db"] == sa["db"] and sr["html"] == fresh["html"], f"the reloaded window ends on a different reply: {sr['db']} {sr['body']!r}"
            browser.close()
    finally:
        gate.set()


@pytest.mark.flaky(reruns=0)
def test_a_window_that_joins_mid_hold_keeps_the_delivered_reply(_stack):
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    canon = _canon(_stack)
    gate = threading.Event()
    tag = "keepjoin"
    try:
        with sync_playwright() as pw:
            browser = _launch(pw)
            a = _open(_ctx(browser), fbase, canon, tag)
            entry = _script(tag, gate)
            _type_send(a, "Wait by the stairs.")
            _wait_stub_took(entry)
            b = _open(_ctx(browser), fbase, canon, tag)   # opened while the reply is held
            b.wait_for_function("() => document.querySelectorAll('#chat-history .msg.msg-ai .ai-spinner, #chat-history .msg.msg-ai [data-held-writing]').length === 1", timeout=30000)
            gate.set()
            sa, sb = _settle(a, tag), _settle(b, tag)
            _assert_kept(sa, "sending window", tag)
            _assert_kept(sb, "joined window", tag)
            assert sa["db"] == sb["db"] and sa["html"] == sb["html"], f"the windows ended on different replies:\nA: {sa['html']}\nB: {sb['html']}"
            browser.close()
    finally:
        gate.set()


@pytest.mark.flaky(reruns=0)
def test_an_unheld_reply_settles_as_before(_stack):
    """The hold off (as for a casting turn, the non-game build, or a store with the hold saved off): the reply streams in several deltas, nothing is kept, and both
    windows still end on exactly what a reload renders."""
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    canon = _canon(_stack)
    tag = "keepunheld"
    _set_hold(_stack, False)
    try:
        with sync_playwright() as pw:
            browser = _launch(pw)
            a = _open(_ctx(browser), fbase, canon, tag)
            b = _open(_ctx(browser), fbase, canon, tag)
            STUB.script.append({"tool_calls": [{"name": "whereabouts", "args": {}}]})
            STUB.script.append({"deltas": [f"{tag}-00 the kettle sings. ", f"{tag}-01 someone laughs."], "delay": 0.3})
            _type_send(a, "Put the kettle on.")
            sa, sb = _settle(a, tag), _settle(b, tag)
            fresh = _fresh(browser, fbase, canon, tag)
            for st, who in ((sa, "sending window"), (sb, "second window")):
                assert st["n"] == 1 and st["db"] == fresh["db"] and st["html"] == fresh["html"], f"{who}: differs from a reload:\n{st['html']}\nfresh: {fresh['html']}"
                assert st["pos"] == [], f"{who}: the reply moved after it was first shown: top {st['pos0']} then {st['pos']}"   # ORW-1719
            browser.close()
    finally:
        _set_hold(_stack, True)
