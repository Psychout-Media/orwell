"""ORW-1610 (ORW-1004 leftover) - on a TV (1920x1080 at 100% and at 150% zoom = 1280x720 at scale 1.5) the headshot studio, the Hall of Fame and the
"What You Know" window each fit: the window sits inside the screen, every control in it is on screen and reachable, nothing overlaps the window's own
buttons, and each tap target is at least 24px (WCAG 2.5.8). Real app + real scripts in headless Chromium, routes stubbed; no model. Roles only.
Auto-marked ``browser``."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

CASES = [(1920, 1080, 1), (1280, 720, 1.5)]
_HOUSE = [{"id": "npc:%d" % i, "name": "Houseguest Number %d" % i, "status": "active"} for i in range(1, 16)]
_ME = {"id": "player", "name": "The Player", "status": "active"}
_SEASONS = [{"season": n, "placement": 1 + n % 3, "result": "won" if n % 2 else "lost", "castSize": 16, "compWins": n,
             "winnerName": "Winner %d" % n, "runnerUpName": "Runner %d" % n,
             "bestMove": {"kind": "alliance-built", "actor": "player", "subject": "npc:%d" % n},
             "worstBetrayal": {"kind": "vote-flip", "actor": "npc:%d" % n, "subject": "player"}} for n in range(1, 7)]
_FACTS = [{"id": "f%d" % i, "content": "Houseguest Number %d said something worth remembering about the vote this week, at some length." % (i % 15 + 1),
           "source": "witnessed" if i % 2 else "told", "subject": "npc:%d" % (i % 15 + 1)} for i in range(40)]

# every visible control of a window: on screen, and at least 24px each way
_PROBE = """(sel) => { const root = document.querySelector(sel); if (!root) return {missing: true};
  const R = root.getBoundingClientRect(); const W = window.innerWidth, H = window.innerHeight;
  const off = [], small = [], blocked = [];
  for (const b of root.querySelectorAll('button, [role=button], a[href], input, select, textarea')) {
    let r = b.getBoundingClientRect(); const cs = getComputedStyle(b);
    if (!r.width || !r.height || cs.visibility === 'hidden' || cs.display === 'none') continue;
    const exempt = b.classList.contains('tap-exempt');   // the kit's window lights, exempt by its own ruling
    if (r.right > W + 1 || r.left < -1) off.push((b.id || b.className || b.tagName) + '');
    // reachable: scrolled into view, its centre must hit the control itself (not clipped by a container that does not scroll, not covered by another element)
    b.scrollIntoView({block: 'nearest', inline: 'nearest'});
    r = b.getBoundingClientRect();
    const hit = document.elementFromPoint(Math.min(W - 1, Math.max(0, r.left + r.width / 2)), Math.min(H - 1, Math.max(0, r.top + r.height / 2)));
    if (!exempt && (!hit || !(b === hit || b.contains(hit) || (b.type === 'checkbox' || b.type === 'radio') && (b.closest('label') || b.parentElement).contains(hit)))) blocked.push((b.id || b.className || b.tagName) + '');
    if (!exempt && (r.width < 24 || r.height < 24)) small.push((b.id || b.className || b.tagName) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height));
  }
  return {win: [Math.round(R.left), Math.round(R.top), Math.round(R.right), Math.round(R.bottom)], W, H, off, small, blocked,
          inside: R.left >= -1 && R.top >= -1 && R.right <= W + 1 && R.bottom <= H + 1,
          sideways: root.scrollWidth - root.clientWidth}; }"""


@pytest.fixture(scope="module")
def fe():
    import responsive_matrix as rm
    proc = rm.boot_fe()
    yield rm.FE
    rm.stop_fe(proc)


def _stub(page, path, body):
    page.route("**" + path, lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(body)))


def _page(p, fe, vw, vh, dsf):
    browser = p.chromium.launch()
    page = browser.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=dsf).new_page()
    _stub(page, "/api/orwell/state", {"started": True, "phase": "week", "moment": "week", "week": 3, "asleep": [], "player": _ME, "house": _HOUSE})
    _stub(page, "/api/orwell/status", {"started": True, "phase": "week", "week": 3, "nominees": []})
    _stub(page, "/api/orwell/whereabouts", {"whereabouts": {"room": "living-room", "present": _HOUSE}})
    _stub(page, "/api/orwell/roster", {"roster": [_ME] + _HOUSE})
    _stub(page, "/api/orwell/hall-of-fame", {"seasons": _SEASONS})
    _stub(page, "/api/orwell/knowledge", {"items": _FACTS})
    _stub(page, "/api/orwell/portrait/library*", {"headshots": []})
    _stub(page, "/api/orwell/portrait/intake", {"present": True, "mode": "reference", "finalized": False, "generating": False,
                                                "candidates": 3, "options": [{"index": i, "v": "v%d" % i, "ref": "/x/%d" % i} for i in range(3)], "job": None})
    page.goto(fe, wait_until="domcontentloaded")
    return browser, page


def _wait(page, expr, what):
    for _ in range(200):  # evaluate, not wait_for_function: the app's CSP refuses the latter's string eval
        if page.evaluate(expr):
            return
        page.wait_for_timeout(150)
    raise AssertionError(what)


def _check(page, sel, vw, vh, dsf):
    page.add_style_tag(content="*{animation:none!important;transition:none!important}")
    page.wait_for_timeout(400)
    got = page.evaluate(_PROBE, sel)
    tag = f"{sel} at {vw}x{vh}@{dsf}: {got}"
    assert not got.get("missing"), tag
    assert got["inside"], "the window is not inside the screen: " + tag
    assert not got["off"], "a control is past the side of the screen: " + tag
    assert not got["small"], "a tap target is under 24px: " + tag
    assert not got["blocked"], "a control cannot be clicked (clipped or covered): " + tag
    assert got["sideways"] <= 1, "the window scrolls sideways: " + tag


@pytest.mark.parametrize("vw,vh,dsf", CASES)
def test_the_hall_of_fame_fits(fe, vw, vh, dsf):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        browser, page = _page(p, fe, vw, vh, dsf)
        try:
            _wait(page, "!!document.getElementById('sidebar-hall-btn')", "the Hall of Fame entry never appeared")
            page.evaluate("document.getElementById('sidebar-hall-btn').click()")
            _wait(page, "!!document.querySelector('#orwell-hall-of-fame .ow-title') && document.querySelectorAll('#orwell-hall-of-fame li, #orwell-hall-of-fame dt').length > 3", "the Hall never filled")
            _check(page, "#orwell-hall-of-fame", vw, vh, dsf)
        finally:
            browser.close()


@pytest.mark.parametrize("vw,vh,dsf", CASES)
def test_the_knowledge_window_fits(fe, vw, vh, dsf):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        browser, page = _page(p, fe, vw, vh, dsf)
        try:
            _wait(page, "typeof window._orwellMemoryOpen === 'function'", "the memory window seam never appeared")
            page.evaluate("window._orwellMemoryOpen()")
            _wait(page, "document.querySelectorAll('#orwell-memory .omw-fact').length > 5", "the knowledge window never filled")
            _check(page, "#orwell-memory", vw, vh, dsf)
        finally:
            browser.close()


@pytest.mark.parametrize("vw,vh,dsf", CASES)
def test_the_headshot_studio_fits(fe, vw, vh, dsf):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        browser, page = _page(p, fe, vw, vh, dsf)
        try:
            _wait(page, "!!document.getElementById('user-bar-settings')", "the settings entry never appeared")
            page.evaluate("document.getElementById('user-bar-settings').click()")
            _wait(page, "!!document.querySelector('#settings-headshot .hs-cand, #settings-headshot button')", "the studio never mounted in settings")
            _check(page, "#settings-modal", vw, vh, dsf)   # the tab Settings opens on (Appearance) fits too
            # ORW-1722: the studio lives on the Account tab; on any other tab it is hidden and the probe above skips every control in it
            page.evaluate("document.getElementById('settings-tab-account').click()")
            _wait(page, "(() => { const b = document.querySelector('#settings-headshot .hs-cand, #settings-headshot button');"
                        " return !!b && b.getBoundingClientRect().width > 0; })()", "the studio is not showing on the Account tab")
            page.evaluate("document.getElementById('settings-headshot').scrollIntoView()")
            _check(page, "#settings-modal", vw, vh, dsf)
        finally:
            browser.close()
