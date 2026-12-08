"""ORW-1385 (browser gate) - a held, checked game reply is revealed progressively, at desktop and phone sizes.

The real stack (engine + FE + a scripted stub, the ORW-1235 held-reply rig): with the hold on the whole reply arrives as ONE delta; the sender's window must then
paint it word by word (every painted state an exact prefix of the final reply, in order), keep a visually hidden full-text copy for screen readers while the
animated copy is aria-hidden, finish in a few seconds, and settle on the same bubble as before. A key press shows the rest at once; reduced motion shows it at once.
Sizes: 1280x720 and iPhone 390x844 (touch). Roles only; the reply text is a counter, never player text.
"""
import json
import re
import time
import urllib.request

import pytest

from test_m0_3_midgen_join import _stack, _set_hold, _type_send, _post_form, _kick_turn_async, STUB  # noqa: F401  (fixture + shared rig)

CASES = [(1280, 720, 1, False), (390, 844, 3, True)]
WORDS = 70
LONG_WORDS = 220


def _reply(tag, n):
    """A counter reply with tokens unique to the test (the module stack keeps one canonical session, so earlier bubbles stay on the page)."""
    return " ".join(f"{tag}{i:03d}" for i in range(n)) + "."

_PROBE = """
window.__snaps = [];
const rec = () => {
  const els = document.querySelectorAll('#chat-history .msg-ai .live-reply-content');
  const el = els[els.length - 1];
  if (!el) return;
  const sr = document.querySelector('#chat-history [data-reveal-sr]');
  window.__snaps.push({ t: performance.now(), text: el.textContent || '', hidden: el.getAttribute('aria-hidden') === 'true', sr: sr ? (sr.textContent || '') : null });
  if (window.__snaps.length > 4000) window.__snaps.shift();
};
document.addEventListener('DOMContentLoaded', () => {
  new MutationObserver(rec).observe(document.getElementById('chat-history') || document.body, { subtree: true, childList: true, characterData: true });
});
"""


def _norm(s):
    return re.sub(r"\s+", " ", s).strip()


def _canon(fbase, stack):
    """The module stack's ONE canonical game session: the first call binds it with a real turn (as the ORW-1235 held-reply tests do), later calls reuse it."""
    got = json.loads(urllib.request.urlopen(fbase + "/api/orwell/game-session", timeout=10).read()).get("sessionId")
    if got:
        return got
    sess = _post_form(fbase, "/api/session", {"name": "orw1385", "model": "stub-narrator", "skip_validation": "true", "endpoint_id": stack["endpoint_id"]}).get("id")
    assert sess, "could not create the FE chat session"
    STUB.script.append({"deltas": ["The house settles again."], "delay": 0})
    _kick_turn_async(fbase, "Take stock of the house.", sess).join(timeout=120)
    got = json.loads(urllib.request.urlopen(fbase + "/api/orwell/game-session", timeout=10).read()).get("sessionId")
    assert got, "the first turn did not bind the canonical game session"
    return got


def _open(pw, fbase, stack, vw, vh, dsf, touch, reduced=False):
    browser = pw.chromium.launch()
    ctx = browser.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=dsf, has_touch=touch, is_mobile=touch,
                              reduced_motion="reduce" if reduced else "no-preference")
    ctx.add_init_script(_PROBE)
    page = ctx.new_page()
    canon = _canon(fbase, stack)
    page.goto(fbase + "/", wait_until="load", timeout=30000)
    page.wait_for_function("(id) => window.sessionModule && window.sessionModule.getCurrentSessionId() === id", arg=canon, timeout=30000)
    return browser, page


def _settled(page, last):
    try:
        _settled_wait(page, last)
    except Exception:
        d = page.evaluate("() => ({ snaps: window.__snaps.length, last: (window.__snaps[window.__snaps.length - 1] || {}).text, sr: document.querySelectorAll('[data-reveal-sr]').length,"
                          " ai: Array.from(document.querySelectorAll('#chat-history .msg-ai')).map(e => [(e.textContent || '').slice(-30), (e.dataset || {}).dbId || '']) })")
        raise AssertionError(f"never settled: {d}")


def _settled_wait(page, last):
    page.wait_for_function(
        "(last) => { const els = Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).filter(e => (e.textContent || '').includes(last)); "
        "return els.length === 1 && !!(els[0].dataset && els[0].dataset.dbId) && !document.querySelector('[data-reveal-sr]'); }",
        arg=last, timeout=60000)


_SETTLED_JS = ("(last) => { const els = Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).filter(e => (e.textContent || '').includes(last)); "
               "return els.length === 1 && !!(els[0].dataset && els[0].dataset.dbId) && !document.querySelector('[data-reveal-sr]'); }")
TICK_MS = 16  # the reveal's own tick (static/js/replyReveal.js)


def _send_on_a_driven_clock(page, text):
    """ORW-1504: the reveal is paced by the page clock (a 16 ms timer, performance.now), so on a starved runner the same reveal paints in a few big steps
    (#3884's queue run: 6, then 3, against the 8 this test asks for; reproduced every time with CPU throttling). The page's clock is installed before the
    send and then driven one reveal tick at a time from here, so the reveal paints the same states however slow the runner is."""
    page.wait_for_function("() => { const m = document.querySelector('#message'); return !!m && !m.disabled; }", timeout=60000)
    page.clock.install()
    page.click("#message", timeout=30000)
    page.fill("#message", text, timeout=30000)
    page.keyboard.press("Enter")


def _settled_on_the_driven_clock(page, last, limit_s=90.0):
    end = time.time() + limit_s
    while time.time() < end:
        page.clock.run_for(TICK_MS)
        if page.evaluate(_SETTLED_JS, last):
            return
    _settled(page, last)  # not settled in time: the shared wait reports what the page shows


@pytest.mark.parametrize("vw,vh,dsf,touch", CASES)
def test_a_held_reply_is_revealed_word_by_word_and_settles_unchanged(_stack, vw, vh, dsf, touch):
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    with sync_playwright() as pw:
        try:
            browser, page = _open(pw, fbase, _stack, vw, vh, dsf, touch)
        except Exception as e:
            pytest.skip(f"chromium unavailable: {e}")
        tag, REPLY = f"ra{vw}x", _reply(f"ra{vw}x", WORDS)
        STUB.script.append({"deltas": [REPLY], "delay": 0})
        _send_on_a_driven_clock(page, "Look around the room for a while.")
        _settled_on_the_driven_clock(page, f"{tag}{WORDS - 1:03d}")
        snaps = [s for s in page.evaluate("() => window.__snaps") if s["text"].startswith(tag)]
        texts = [_norm(s["text"]) for s in snaps]
        distinct = list(dict.fromkeys(texts))
        full = _norm(REPLY)
        want = 3 if touch else 8  # the phone emulation paints far fewer frames (a slow main thread); a real device paints each frame
        assert len(distinct) >= want, f"{vw}x{vh}: the reply appeared in {len(distinct)} steps, not progressively: {distinct[:3]}"
        assert len(distinct[0]) < (len(full) * 3) // 4, f"{vw}x{vh}: the first thing shown was already most of the reply: {distinct[0]!r}"
        for a, b in zip(distinct, distinct[1:]):
            assert b.startswith(a), f"{vw}x{vh}: a painted state is not a prefix of the next (re-ordered or altered): {a[-40:]!r} -> {b[-40:]!r}"
        assert distinct[-1] == full, f"{vw}x{vh}: the reveal did not end on the whole reply: {distinct[-1][-60:]!r}"
        shown = [s["t"] for s in snaps]
        span = shown[-1] - shown[0]
        assert 200 <= span <= 5000, f"{vw}x{vh}: the reveal took {span:.0f} ms (want a few seconds at most)"
        # screen readers: the full text is available from the first moment, the animated copy is hidden from them
        assert any(s["sr"] is not None and _norm(s["sr"]) == full and s["hidden"] for s in snaps), f"{vw}x{vh}: no hidden full-text copy while revealing"
        first_sr = snaps[0]
        assert first_sr["sr"] is not None and _norm(first_sr["sr"]) == full, f"{vw}x{vh}: the full text was not available to assistive tech at the first paint"
        # settled: one bubble, the full reply, no leftover a11y copy or aria-hidden
        end = page.evaluate("(arg) => ({ sr: document.querySelectorAll('[data-reveal-sr]').length, hid: document.querySelectorAll('#chat-history [aria-hidden=\"true\"].live-reply-content').length,"
                            " body: Array.from(document.querySelectorAll('#chat-history .msg-ai')).map(e => (e.textContent || '')).filter(t => t.includes(arg)) })", f"{tag}{WORDS - 1:03d}")
        assert end["sr"] == 0 and end["hid"] == 0 and len(end["body"]) == 1 and full in _norm(end["body"][0]), f"{vw}x{vh}: not settled cleanly: {end['sr']} {end['hid']} {len(end['body'])}"
        # the page never grew a sideways scroll from the reveal
        assert page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"), f"{vw}x{vh}: horizontal overflow"
        browser.close()


@pytest.mark.parametrize("vw,vh,dsf,touch", CASES)
def test_a_key_press_shows_the_rest_of_the_reply_at_once(_stack, vw, vh, dsf, touch):
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    with sync_playwright() as pw:
        try:
            browser, page = _open(pw, fbase, _stack, vw, vh, dsf, touch)
        except Exception as e:
            pytest.skip(f"chromium unavailable: {e}")
        tag, LONG_REPLY = f"lg{vw}x", _reply(f"lg{vw}x", LONG_WORDS)
        last = f"{tag}{LONG_WORDS - 1:03d}"
        STUB.script.append({"deltas": [LONG_REPLY], "delay": 0})
        # ORW-1555: on the driven clock too. A starved runner jumped the wall-clock reveal past 1500 characters in one paint, so "under way" was never seen.
        _send_on_a_driven_clock(page, "Sit and watch the hall.")
        end_by = time.time() + 90
        while not page.evaluate("(tg) => window.__snaps.some(s => s.text.startsWith(tg) && s.text.length < 1500)", tag):  # the reveal is under way
            assert time.time() < end_by, f"{vw}x{vh}: the reveal never started"
            page.clock.run_for(TICK_MS)
        seen = page.evaluate("() => window.__snaps.length")  # by position: the page clock stands still across the key press
        page.keyboard.press("Shift")
        _settled_on_the_driven_clock(page, last)
        after = list(dict.fromkeys(_norm(s["text"]) for s in page.evaluate("() => window.__snaps")[seen:] if s["text"].startswith(tag)))
        full = _norm(LONG_REPLY)
        assert all(full.startswith(a) for a in after), "a painted state after the skip is not a prefix of the reply"
        # without the skip the reveal runs ~2.5 s (many steps); with it, at most the paint already in flight, then the whole reply
        if not touch:  # the phone emulation paints so few frames that the reveal has only a handful of steps either way
            assert len(after) <= 3, f"{vw}x{vh}: the reveal went on after the key press ({len(after)} more steps)"
        end = page.evaluate("(l) => Array.from(document.querySelectorAll('#chat-history .msg-ai')).filter(e => (e.textContent || '').includes(l)).length", last)
        assert end == 1 and page.evaluate("() => document.querySelectorAll('[data-reveal-sr]').length") == 0
        browser.close()


@pytest.mark.parametrize("vw,vh,dsf,touch", CASES)
def test_reduced_motion_shows_the_held_reply_at_once(_stack, vw, vh, dsf, touch):
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    with sync_playwright() as pw:
        try:
            browser, page = _open(pw, fbase, _stack, vw, vh, dsf, touch, reduced=True)
        except Exception as e:
            pytest.skip(f"chromium unavailable: {e}")
        tag, REPLY = f"rm{vw}x", _reply(f"rm{vw}x", WORDS)
        STUB.script.append({"deltas": [REPLY], "delay": 0})
        _type_send(page, "Stand by the window.")
        _settled(page, f"{tag}{WORDS - 1:03d}")
        texts = list(dict.fromkeys(_norm(s["text"]) for s in page.evaluate("() => window.__snaps") if s["text"].startswith(tag)))
        assert texts == [_norm(REPLY)], f"{vw}x{vh}: reduced motion still revealed in {len(texts)} steps"
        browser.close()
