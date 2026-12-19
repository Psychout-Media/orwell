"""ORW-1306 (PR 2, browser gate): the "writing" place-holder of a held game reply.

Kevin's ruling (2026-12-01): during a game turn the reply is held server-side until checked, the player sees a "writing" indicator, and the checked reply is
delivered whole. The server sends `held` when the first prose goes into the hold and `held_end` plus ONE delta at delivery; the classic page now shows a
diegetic place-holder between the two, in the sending window and in a second window alike.

Real engine + real FE + the scripted stub (the ORW-1235 held-reply rig: a GATE holds the stub's stream open after its prose, so the reply stays held until the
test releases it) + a real Chromium. Each test: the label appears on `held` (instead of the spinner, never beside it), and goes on delivery, Stop, an upstream
failure, a reload, a session switch; a turn with the hold off never shows it. Roles only; the reply text is a tag, never player text.
Screenshots of the place-holder (light and a house theme) are written to $ORW1306_SHOT_DIR when it is set.
"""
from __future__ import annotations

import json
import os
import threading
import time

import pytest

from test_m0_3_midgen_join import (  # noqa: F401  (the shared real-stack fixture + the per-test fresh stub queue)
    _stack, _fresh_stub_script, _canon, _set_hold, _type_send, _post_form, _wait_stub_took, STUB,
)

pytestmark = pytest.mark.browser

COPY = ("The story is taking shape", "The producers are writing it up")  # narratorWaitCopy('writing'): a started season, or the casting finalize

# Every change in the transcript is sampled: how many place-holders, their text, spinners, and whether this test's reply text is on screen.
_PROBE = """
window.__hw = []; window.__hwTag = '';
const rec = () => {
  const box = document.getElementById('chat-history');
  if (!box) return;
  const labels = box.querySelectorAll('[data-held-writing]');
  const tag = window.__hwTag;
  const s = { n: labels.length, text: labels.length ? (labels[0].textContent || '') : '', spin: box.querySelectorAll('.msg.msg-ai .ai-spinner').length,
              reply: !!tag && Array.from(box.querySelectorAll('.msg.msg-ai')).some(e => (e.textContent || '').includes(tag)) };
  const last = window.__hw[window.__hw.length - 1];
  if (!last || last.n !== s.n || last.text !== s.text || last.spin !== s.spin || last.reply !== s.reply) window.__hw.push(s);
  if (window.__hw.length > 4000) window.__hw.shift();
};
document.addEventListener('DOMContentLoaded', () => {
  new MutationObserver(rec).observe(document.getElementById('chat-history') || document.body, { subtree: true, childList: true, characterData: true });
});
"""

_LABEL_JS = "() => { const l = document.querySelectorAll('#chat-history [data-held-writing]'); return l.length === 1 && (l[0].textContent || '').trim().length > 0; }"
_NO_LABEL_JS = "() => document.querySelectorAll('[data-held-writing]').length === 0"
_IDLE_JS = ("() => { const cm = window.chatModule, sm = window.sessionModule; const cur = sm && sm.getCurrentSessionId && sm.getCurrentSessionId();"
            " return !(cm && cm.hasActiveStream && cm.hasActiveStream(cur)); }")
_LABEL_INFO_JS = """() => { const l = document.querySelector('#chat-history [data-held-writing]'); if (!l) return null;
  const dots = l.querySelector('.ow-held-writing-dots'), dot = dots && dots.querySelector('span');
  return { text: (l.querySelector('.ow-held-writing-text') || {}).textContent || '', role: l.getAttribute('role'), live: l.getAttribute('aria-live'),
           dotsHidden: !!dots && dots.getAttribute('aria-hidden') === 'true', anim: dot ? getComputedStyle(dot).animationName : '',
           inBubble: !!l.closest('.msg.msg-ai'), inReply: !!l.closest('.stream-content, .live-reply-content'),
           spinners: document.querySelectorAll('#chat-history .msg.msg-ai .ai-spinner').length }; }"""


def _two(tag, what):
    """Two sentences: the loop passes a sentence on once the next one has started, so the first sentence (and with it `held`) reaches the hold while the
    stub's gate still keeps the stream open; a one-sentence reply would reach the hold only when the stream ends."""
    return [f"{tag}-00 {what}. ", f"{tag}-01 then nothing moves."]


def _reply_js(tag):
    return ("(tag) => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).filter(e => (e.textContent || '').includes(tag))"
            ".map(e => ({ db: (e.dataset && e.dataset.dbId) || '', body: ((e.querySelector('.body') || {}).textContent || '').trim() }))")


def _ctx(browser, reduced=False, viewport=None):
    ctx = browser.new_context(reduced_motion="reduce" if reduced else "no-preference", viewport=viewport or {"width": 1280, "height": 800})
    ctx.add_init_script(_PROBE)
    return ctx


def _open(ctx, fbase, canon, tag):
    page = ctx.new_page()
    page.goto(fbase + "/", wait_until="load", timeout=30000)
    page.wait_for_function("(id) => window.sessionModule && window.sessionModule.getCurrentSessionId() === id", arg=canon, timeout=30000)
    page.evaluate("(t) => { window.__hwTag = t; }", tag)
    return page


def _launch(pw):
    try:
        return pw.chromium.launch()
    except Exception as e:
        pytest.skip(f"chromium unavailable: {e}")


def _wait_label(page, who):
    try:
        page.wait_for_function(_LABEL_JS, timeout=30000)
    except Exception:
        raise AssertionError(f"{who}: no 'writing' place-holder while the reply was held: {page.evaluate('() => window.__hw.slice(-6)')}")
    info = page.evaluate(_LABEL_INFO_JS)
    assert info["text"] in COPY, f"{who}: unexpected copy {info['text']!r}"
    assert info["role"] == "status" and info["live"] == "polite" and info["dotsHidden"], f"{who}: not a polite status region: {info}"
    assert info["inBubble"] and not info["inReply"], f"{who}: the place-holder must sit in the reply bubble, outside the reply container: {info}"
    assert info["spinners"] == 0, f"{who}: the spinner stayed beside the place-holder: {info}"
    return info


def _history(page):
    return page.evaluate("() => window.__hw")


def _assert_clean_history(hist, who):
    assert any(s["n"] == 1 for s in hist), f"{who}: the place-holder never showed: {hist[-6:]}"
    assert all(s["n"] <= 1 for s in hist), f"{who}: two place-holders at once: {[s for s in hist if s['n'] > 1][:3]}"
    assert not any(s["n"] and s["spin"] for s in hist), f"{who}: place-holder and spinner together: {[s for s in hist if s['n'] and s['spin']][:3]}"
    assert not any(s["n"] and s["reply"] for s in hist), f"{who}: place-holder still up once the reply was on screen: {[s for s in hist if s['n'] and s['reply']][:3]}"


def _shot(page, name):
    d = os.environ.get("ORW1306_SHOT_DIR")
    if not d:
        return
    os.makedirs(d, exist_ok=True)
    bubble = page.locator("#chat-history .msg.msg-ai:has([data-held-writing])").last
    try:
        bubble.scroll_into_view_if_needed(timeout=5000)
        page.wait_for_timeout(300)  # let the copy (set one tick after the region) and the theme paint
        page.screenshot(path=os.path.join(d, f"{name}-page.png"))
        bubble.screenshot(path=os.path.join(d, f"{name}-bubble.png"))
    except Exception as e:  # screenshots are evidence, never the gate
        print(f"[orw1306] screenshot {name} failed: {e}", flush=True)


@pytest.mark.flaky(reruns=0)
def test_the_label_shows_while_held_and_one_whole_reply_replaces_it_in_both_windows(_stack):
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    canon = _canon(_stack)
    gate = threading.Event()
    tag = "hwboth"
    try:
        with sync_playwright() as pw:
            browser = _launch(pw)
            a = _open(_ctx(browser), fbase, canon, tag)
            b = _open(_ctx(browser), fbase, canon, tag)   # a second window on the same game, watching
            entry = {"deltas": [f"{tag}-00 the hall goes quiet. ", f"{tag}-01 a door clicks shut."], "delay": 0, "gate": gate}
            STUB.script.append(entry)
            _type_send(a, "Wait in the hall and listen.")
            _wait_stub_took(entry)
            info_a, info_b = _wait_label(a, "sending window"), _wait_label(b, "second window")
            assert info_a["text"] == info_b["text"], f"the two windows read differently: {info_a['text']!r} vs {info_b['text']!r}"
            assert info_a["anim"] == "ow-held-writing-dot", f"the dots should move when motion is allowed: {info_a}"
            for p in (a, b):
                assert not p.evaluate("(t) => (document.getElementById('chat-history').textContent || '').includes(t)", tag), "part of the held reply was shown"
            gate.set()
            for p, who in ((a, "sending window"), (b, "second window")):
                p.wait_for_function("(t) => { const e = Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).filter(x => (x.textContent || '').includes(t + '-01'));"
                                    " return e.length === 1 && !!(e[0].dataset && e[0].dataset.dbId); }", arg=tag, timeout=60000)
                p.wait_for_function(_IDLE_JS, timeout=30000)
                assert p.evaluate(_NO_LABEL_JS), f"{who}: the place-holder outlived the reply"
                _assert_clean_history(_history(p), who)
            ra, rb = a.evaluate(_reply_js(tag), tag), b.evaluate(_reply_js(tag), tag)
            assert len(ra) == 1 and len(rb) == 1, f"one reply bubble per window: A={ra} B={rb}"
            assert ra[0]["db"] == rb[0]["db"] and ra[0]["body"] == rb[0]["body"], f"the windows ended on different replies: A={ra} B={rb}"
            assert f"{tag}-00" in ra[0]["body"] and f"{tag}-01" in ra[0]["body"], f"not the whole reply: {ra[0]['body']!r}"
            assert not any(c in ra[0]["body"] for c in COPY), "the place-holder copy leaked into the reply"
            browser.close()
    finally:
        gate.set()


@pytest.mark.flaky(reruns=0)
def test_no_label_when_held_never_arrives(_stack):
    """The hold off (as for a casting turn or the non-game build): the reply streams unheld and no place-holder ever shows."""
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    canon = _canon(_stack)
    tag = "hwunheld"
    _set_hold(_stack, False)
    try:
        with sync_playwright() as pw:
            browser = _launch(pw)
            page = _open(_ctx(browser), fbase, canon, tag)
            STUB.script.append({"deltas": [f"{tag}-00 the kettle sings. ", f"{tag}-01 someone laughs."], "delay": 0.3})
            _type_send(page, "Put the kettle on.")
            page.wait_for_function("(t) => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).some(e => (e.textContent || '').includes(t + '-01'))", arg=tag, timeout=60000)
            page.wait_for_function(_IDLE_JS, timeout=30000)
            hist = _history(page)
            assert not any(s["n"] for s in hist), f"a place-holder showed on a turn that was never held: {[s for s in hist if s['n']][:3]}"
            browser.close()
    finally:
        _set_hold(_stack, True)


@pytest.mark.flaky(reruns=0)
def test_stop_clears_the_label(_stack):
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    canon = _canon(_stack)
    gate = threading.Event()
    tag = "hwstop"
    try:
        with sync_playwright() as pw:
            browser = _launch(pw)
            page = _open(_ctx(browser), fbase, canon, tag)
            entry = {"deltas": _two(tag, "the lights dim"), "delay": 0, "gate": gate}
            STUB.script.append(entry)
            _type_send(page, "Sit on the stairs.")
            _wait_stub_took(entry)
            _wait_label(page, "sending window")
            page.wait_for_function("() => { const b = document.querySelector('.send-btn'); return !!b && b.dataset.mode === 'streaming'; }", timeout=20000)
            page.click(".send-btn")
            page.wait_for_function(_NO_LABEL_JS, timeout=20000)
            page.wait_for_function("() => document.querySelector('.send-btn').dataset.mode !== 'streaming'", timeout=20000)
            for _ in range(8):  # and it stays gone (no late frame brings it back)
                assert page.evaluate(_NO_LABEL_JS), f"the place-holder came back after Stop: {_history(page)[-4:]}"
                page.wait_for_timeout(250)
            browser.close()
    finally:
        gate.set()


@pytest.mark.flaky(reruns=0)
def test_an_upstream_failure_mid_hold_clears_the_label(_stack):
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    canon = _canon(_stack)
    gate = threading.Event()
    tag = "hwdrop"
    try:
        with sync_playwright() as pw:
            browser = _launch(pw)
            page = _open(_ctx(browser), fbase, canon, tag)
            entry = {"deltas": _two(tag, "the camera whirs"), "delay": 0, "gate": gate, "drop": True}  # the narrator's connection drops after its prose
            STUB.script.append(entry)
            _type_send(page, "Look at the camera.")
            _wait_stub_took(entry)
            _wait_label(page, "sending window")
            gate.set()
            try:
                page.wait_for_function(_NO_LABEL_JS, timeout=60000)
                page.wait_for_function(_IDLE_JS, timeout=60000)
            except Exception:
                raise AssertionError(f"the place-holder stayed after the turn failed: {_history(page)[-6:]}")
            browser.close()
    finally:
        gate.set()


@pytest.mark.flaky(reruns=0)
def test_a_reload_mid_hold_shows_one_waiting_state_then_one_reply(_stack):
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    canon = _canon(_stack)
    gate = threading.Event()
    tag = "hwreload"
    try:
        with sync_playwright() as pw:
            browser = _launch(pw)
            ctx = _ctx(browser)
            page = _open(ctx, fbase, canon, tag)
            entry = {"deltas": _two(tag, "the pool lights flicker"), "delay": 0, "gate": gate}
            STUB.script.append(entry)
            _type_send(page, "Walk out to the pool.")
            _wait_stub_took(entry)
            _wait_label(page, "sending window")
            page.reload(wait_until="load", timeout=30000)
            page.wait_for_function("(id) => window.sessionModule && window.sessionModule.getCurrentSessionId() === id", arg=canon, timeout=30000)
            page.evaluate("(t) => { window.__hwTag = t; }", tag)
            waiting = "() => document.querySelectorAll('#chat-history .msg.msg-ai .ai-spinner, #chat-history [data-held-writing]').length"
            page.wait_for_function(waiting + " >= 1", timeout=30000)
            counts = []
            for _ in range(12):
                counts.append(page.evaluate(waiting))
                page.wait_for_timeout(250)
            assert set(counts) == {1}, f"the reloaded window's waiting states while the reply was held: {counts}"
            gate.set()
            page.wait_for_function("(t) => { const e = Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).filter(x => (x.textContent || '').includes(t));"
                                   " return e.length === 1 && !!(e[0].dataset && e[0].dataset.dbId); }", arg=tag, timeout=60000)
            page.wait_for_function(_IDLE_JS, timeout=30000)
            assert page.evaluate(_NO_LABEL_JS), f"the place-holder outlived the reply after a reload: {_history(page)[-4:]}"
            hist = _history(page)
            assert not any(s["n"] and s["reply"] for s in hist), "place-holder and reply on screen together after the reload"
            browser.close()
    finally:
        gate.set()


@pytest.mark.flaky(reruns=0)
def test_a_session_switch_mid_hold_leaves_no_label(_stack):
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    canon = _canon(_stack)
    other = _post_form(fbase, "/api/session", {"name": "orw1306-other", "model": "stub-narrator", "skip_validation": "true", "endpoint_id": _stack["endpoint_id"]}).get("id")
    assert other, "could not create a second chat"
    gate = threading.Event()
    tag = "hwswitch"
    try:
        with sync_playwright() as pw:
            browser = _launch(pw)
            page = _open(_ctx(browser), fbase, canon, tag)
            entry = {"deltas": _two(tag, "the clock ticks on"), "delay": 0, "gate": gate}
            STUB.script.append(entry)
            _type_send(page, "Watch the clock.")
            _wait_stub_took(entry)
            _wait_label(page, "sending window")
            page.evaluate("(s) => window.sessionModule.selectSession(s)", other)
            page.wait_for_function("(s) => window.sessionModule.getCurrentSessionId() === s", arg=other, timeout=20000)
            page.wait_for_function(_NO_LABEL_JS, timeout=20000)
            gate.set()
            deadline = time.time() + 60
            while time.time() < deadline:   # the held run finishes on the server while the player is elsewhere
                st = page.evaluate("async (id) => (await fetch('/api/chat/stream_status/' + id)).json()", canon)
                if st.get("status") != "streaming":
                    break
                assert page.evaluate(_NO_LABEL_JS), "a place-holder showed in the other chat"
                page.wait_for_timeout(250)
            page.evaluate("(s) => window.sessionModule.selectSession(s)", canon)
            page.wait_for_function("(t) => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).filter(x => (x.textContent || '').includes(t)).length === 1", arg=tag, timeout=60000)
            page.wait_for_timeout(1000)
            assert page.evaluate(_NO_LABEL_JS), f"a place-holder came back with the chat: {_history(page)[-4:]}"
            browser.close()
    finally:
        gate.set()


@pytest.mark.flaky(reruns=0)
@pytest.mark.parametrize("theme,reduced", [("light", False), ("the-feed", True)])
def test_the_label_reads_in_the_house_themes_and_respects_reduced_motion(_stack, theme, reduced):
    """The place-holder takes the theme's bubble ink (no colour of its own) and its dots stand still under reduced motion. Writes the screenshots."""
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    canon = _canon(_stack)
    gate = threading.Event()
    tag = f"hwtheme{theme.replace('-', '')}"
    try:
        with sync_playwright() as pw:
            browser = _launch(pw)
            page = _open(_ctx(browser, reduced=reduced), fbase, canon, tag)
            # the theme as the theme picker applies it: its colours, the plain (unglazed) tier and no moving wallpaper, so the screenshot shows the theme's own ink
            page.evaluate("(k) => { const t = window.themeModule; t.applyColors(t.THEMES[k]); t.applyGlassTier('normal'); t.applyBgPattern('none'); }", theme)
            page.wait_for_function("(k) => k === 'light' || document.body.classList.contains('house-theme--' + k)", arg=theme, timeout=10000)
            entry = {"deltas": _two(tag, "the garden lights come on"), "delay": 0, "gate": gate}
            STUB.script.append(entry)
            _type_send(page, "Step into the garden.")
            _wait_stub_took(entry)
            info = _wait_label(page, f"{theme} window")
            want = "none" if reduced else "ow-held-writing-dot"
            assert info["anim"] == want, f"{theme}: dots animation {info['anim']!r}, want {want!r} (reduced motion {reduced})"
            ink = page.evaluate("() => { const l = document.querySelector('[data-held-writing]'); const b = l.closest('.body') || l.parentElement;"
                                " return [getComputedStyle(l).color, getComputedStyle(b).color]; }")
            assert ink[0] == ink[1], f"{theme}: the place-holder should take the bubble's ink: {ink}"
            _shot(page, f"orw1306-writing-{theme}")
            gate.set()
            page.wait_for_function(_IDLE_JS, timeout=60000)
            page.wait_for_function(_NO_LABEL_JS, timeout=30000)
            browser.close()
    finally:
        gate.set()
