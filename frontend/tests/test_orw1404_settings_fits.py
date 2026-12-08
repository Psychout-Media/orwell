"""ORW-1404, the last part: the Settings window is never a scroll inside a scroll and its tab rail never scrolls sideways. In a REAL browser, at the card's sizes,
200% zoom and 200% text, EVERY tab is opened with its real content: no scroll container sits inside another, nothing scrolls sideways, no box that cannot scroll cuts
its content off, and every tab button and every control can be brought wholly on screen. Auto-marked ``browser`` by conftest. No names: roles only."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

#: label: (width, height, root font percent, touch). 640x360 is 1280x720 at 200% browser zoom.
SIZES = {
    "laptop": (1280, 720, 100, False), "tv": (1920, 1080, 100, False), "tablet": (820, 1180, 100, True), "phone": (390, 844, 100, True),
    "phone-small": (375, 667, 100, True), "keyboard": (390, 508, 100, True), "zoom-200": (640, 360, 100, False),
    "phone-text-200": (390, 844, 200, True), "laptop-text-200": (1280, 720, 200, False),
}

_MEASURE = r"""() => {
  const modal = document.getElementById('settings-modal'), bad = [];
  const label = (e) => (e.id ? '#' + e.id : e.tagName.toLowerCase() + (typeof e.className === 'string' && e.className ? '.' + e.className.trim().split(/\s+/)[0] : ''));
  const shown = (e) => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width > 2 && r.height > 2 && c.visibility !== 'hidden' && c.display !== 'none' && c.opacity !== '0'; };
  const auto = (v) => /(auto|scroll)/.test(v);
  const scrollsY = (e) => auto(getComputedStyle(e).overflowY) && e.scrollHeight > e.clientHeight + 1;
  const all = [modal, ...modal.querySelectorAll('*')].filter(shown);
  for (const e of all) {
    if (e.tagName === 'TEXTAREA' || e.tagName === 'INPUT' || e.tagName === 'SELECT' || e.tagName === 'PRE') continue;
    const c = getComputedStyle(e);
    if (scrollsY(e)) for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) if (scrollsY(p)) { bad.push('nested-scroll ' + label(e) + ' in ' + label(p)); break; }
    if (auto(c.overflowX) && e.scrollWidth > e.clientWidth + 1) bad.push('sideways ' + label(e) + ' ' + e.scrollWidth + '>' + e.clientWidth + ' by ' + [...e.querySelectorAll('*')].filter((k) => k.getBoundingClientRect().width && k.getBoundingClientRect().right > e.getBoundingClientRect().left + e.clientWidth + 1).slice(0, 4).map((k) => label(k) + '"' + (k.textContent || '').trim().slice(0, 20) + '"').join(' | '));
    if (/(hidden|clip)/.test(c.overflowY) && c.textOverflow !== 'ellipsis' && e.clientHeight > 8 && e.scrollHeight > e.clientHeight + 3) bad.push('cut-off ' + label(e) + ' ' + e.scrollHeight + '>' + e.clientHeight);
  }
  // every tab button and control: bring it into view with the REAL scrollers only (a hidden box cannot be scrolled by a finger), then it must be whole
  const controls = all.filter((e) => e.matches('.settings-nav-item, .settings-panels button, .settings-panels select, .settings-panels input:not([type=checkbox]):not([type=radio]):not([type=hidden]):not([type=file]):not([type=range]), .settings-panels textarea'));
  for (const e of controls) {
    for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) {
      const c = getComputedStyle(p), r = e.getBoundingClientRect(), q = p.getBoundingClientRect();
      if (auto(c.overflowY) && p.scrollHeight > p.clientHeight) { if (r.bottom > q.bottom) p.scrollTop += Math.min(r.bottom - q.bottom, r.top - q.top); else if (r.top < q.top) p.scrollTop -= q.top - r.top; }
    }
    const r = e.getBoundingClientRect(); let t = Math.max(r.top, 0), b = Math.min(r.bottom, innerHeight), l = Math.max(r.left, 0), rt = Math.min(r.right, innerWidth);
    for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) { const c = getComputedStyle(p); if (c.overflowX !== 'visible' || c.overflowY !== 'visible') { const q = p.getBoundingClientRect(); t = Math.max(t, q.top); b = Math.min(b, q.bottom); l = Math.max(l, q.left); rt = Math.min(rt, q.right); } }
    if (r.height - (b - t) > 2 || r.width - (rt - l) > 2) bad.push('unreachable ' + label(e) + ' "' + (e.textContent || e.value || '').trim().slice(0, 30) + '" cut ' + Math.round(r.width - (rt - l)) + 'x' + Math.round(r.height - (b - t)));
  }
  for (const e of modal.querySelectorAll('.settings-nav-item')) if (shown(e) && e.scrollHeight > e.clientHeight + 3) bad.push('label spills out of ' + label(e) + ' ' + e.scrollHeight + '>' + e.clientHeight);
  return bad;
}"""

#: after a tab is chosen, how much of its panel is on screen (before anything else is scrolled)
_PANEL_SHOWS = r"""() => { const p = document.querySelector('#settings-modal [data-settings-panel]:not(.hidden)'), r = p.getBoundingClientRect();
  let t = Math.max(r.top, 0), b = Math.min(r.bottom, innerHeight);
  for (let e = p.parentElement; e && e !== document.body; e = e.parentElement) if (getComputedStyle(e).overflowY !== 'visible') { const q = e.getBoundingClientRect(); t = Math.max(t, q.top); b = Math.min(b, q.bottom); }
  return b - t; }"""


#: Real long content for the list a player's own setup fills: long endpoint names and addresses, many of them.
_ENDPOINTS = [{"id": "ep%d" % i, "name": "A model endpoint with a long descriptive name number %d" % i, "base_url": "https://models.example.invalid/a/long/provider/path/version-%d/v1" % i,
               "is_enabled": True, "online": True, "status": "ok", "models": ["vendor/a-long-model-name-%d" % i], "has_key": True, "category": "api"} for i in range(1, 8)]


def _as_admin(route):
    answer = route.fetch()
    route.fulfill(response=answer, body=json.dumps(dict(answer.json(), is_admin=True)))


@pytest.fixture(scope="module")
def _browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    import responsive_matrix as rm
    proc = rm.boot_fe()
    try:
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch()
            yield browser, rm.FE
            browser.close()
    finally:
        rm.stop_fe(proc)


@pytest.mark.parametrize("size", list(SIZES))
def test_every_settings_tab_fits_with_one_scroll(_browser, size):
    from _no_engine_page import ready

    browser, base = _browser
    width, height, font, touch = SIZES[size]
    ctx = browser.new_context(viewport={"width": width, "height": height}, has_touch=touch, reduced_motion="reduce", service_workers="block")
    try:
        page = ctx.new_page()
        page.route("**/api/auth/status", _as_admin)  # the owner's view: every tab
        page.route("**/api/model-endpoints", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(_ENDPOINTS)) if route.request.method == "GET" else route.continue_())
        page.goto(base + "/", wait_until="domcontentloaded")
        page.wait_for_function("() => window.OrwellWindowKit && window.uiModule && window.sessionModule && window._orwellOnboardingMount && window._isAdmin && window.adminModule", timeout=30000)
        assert ready(page), "the page never came free of its boot overlays"
        page.add_style_tag(content="#orwell-engine-status { display: none !important; }")
        if font != 100:
            page.evaluate("(f) => { document.documentElement.style.fontSize = f + '%'; }", font)
        page.evaluate("async () => { const m = await import('/static/js/settings.js'); await m.open(); }")
        page.wait_for_function("() => [...document.querySelectorAll('#settings-modal .settings-nav-item')].some((b) => b.getClientRects().length)", timeout=10000)
        page.wait_for_timeout(700)
        tabs = page.evaluate("() => [...document.querySelectorAll('#settings-modal [data-settings-tab]')].filter((b) => getComputedStyle(b).display !== 'none').map((b) => b.dataset.settingsTab)")
        assert {"services", "ai", "appearance", "shortcuts", "account", "system"} <= set(tabs), tabs
        found = {}
        for tab in tabs:
            page.evaluate("(t) => document.querySelector('#settings-modal [data-settings-tab=\"' + t + '\"]').click()", tab)
            page.wait_for_timeout(500)
            showing = page.evaluate(_PANEL_SHOWS)
            bad = page.evaluate(_MEASURE)
            if showing < 100:
                bad.append("the chosen panel shows only %dpx" % showing)
            shot = os.environ.get("ORWELL_SHOTS")
            if shot:
                page.evaluate("(t) => { document.querySelectorAll('#settings-modal, #settings-modal *').forEach((e) => { e.scrollTop = 0; }); document.querySelector('#settings-modal [data-settings-tab=\"' + t + '\"]').click(); }", tab)
                page.wait_for_timeout(300)
                page.screenshot(path=os.path.join(shot, "%s-%s.png" % (size, tab)))
            if bad:
                found[tab] = bad[:8]
        assert not found, "\n".join("%s %s: %s" % (size, t, b) for t, b in found.items())
    finally:
        ctx.close()
