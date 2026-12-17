"""ORW-1415 S1: the fit guard. It opens every surface in `_fit_surfaces.SURFACES` in a REAL browser at the card's sizes and judges what the browser DRAWS
(not the kit's source), with Reduce Motion on. Failures that exist today are listed in `fit_guard_known.json` by surface, size and check: a new failure fails, and
a listed one that stops happening fails too, so the list can only shrink. To rewrite the list after a fix: ORWELL_FIT_WRITE=1 (one pytest process).
This file runs three touch sizes; test_orw1415_fit_guard_{more_touch,wide,4k}_browser.py run the others, so CI can put them on different legs. Auto-marked ``browser``."""
import json
import os
import sys
import time

import pytest

from _settle import frames

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

import _fit_surfaces as s
from _no_engine_page import ready

KNOWN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fit_guard_known.json")

#: label: (width, height, device scale, touch, root font percent). zoom-200 is 1280x720 at 200% browser zoom; keyboard is a phone with the keyboard up.
SIZES = {
    "phone-small": (375, 667, 2, True, 100),
    "phone": (390, 844, 3, True, 100),
    "tablet": (820, 1180, 2, True, 100),
    "laptop": (1280, 720, 1, False, 100),
    "tv": (1920, 1080, 1, False, 100),
    "tv-4k": (3840, 2160, 1, False, 100),
    "keyboard": (390, 508, 3, True, 100),
    "zoom-200": (640, 360, 2, False, 100),
    "text-200": (390, 844, 3, True, 200),
    "landscape": (844, 390, 3, True, 100),
}

#: ORW-1413: the phone turned sideways has a safe area (top, right, bottom, left). env() is 0 in a desktop browser, so the --safe-* tokens stand in.
LANDSCAPE_INSETS = (0, 47, 21, 47)


def emulate_insets(page):
    page.add_style_tag(content=":root { %s }" % "".join(
        "--safe-%s: %dpx !important;" % (side, px) for side, px in zip(("top", "right", "bottom", "left"), LANDSCAPE_INSETS)))

_SHOWN = """(sel) => { const e = document.querySelector(sel); if (!e) return false; const s = getComputedStyle(e), r = e.getBoundingClientRect();
  return s.display !== 'none' && s.visibility !== 'hidden' && parseFloat(s.opacity) > 0.05 && r.width > 1 && r.height > 1 && r.right > 1 && r.left < innerWidth - 1 && r.bottom > 1 && r.top < innerHeight - 1; }"""

_MEASURE = r"""([sel, touch, [it, ir, ib, il]]) => {
  const root = document.querySelector(sel), out = {};
  const add = (k, v) => (out[k] = out[k] || []).push(v);
  const label = (e) => (e.id ? '#' + e.id : e.tagName.toLowerCase() + (typeof e.className === 'string' && e.className ? '.' + e.className.trim().split(/\s+/)[0] : ''));
  const vw = innerWidth, vh = innerHeight, rr = root.getBoundingClientRect();
  let scrolled = false;  // docked in a scrolling rail: the rail owns what is below its fold
  for (let p = root.parentElement; p && p !== document.body; p = p.parentElement) if (/(auto|scroll)/.test(getComputedStyle(p).overflowY)) scrolled = true;
  // ORW-1413: inside the safe area. A box that spans a whole side is a backdrop or a drawer edge: only a floating box answers for the insets.
  const wide = rr.width >= vw - 1, tall = rr.height >= vh - 1;
  const unsafe = !wide && !tall && !scrolled && (rr.left < il - 1 || rr.right > vw - ir + 1 || rr.top < it - 1 || rr.bottom > vh - ib + 1);
  if (unsafe || rr.left < -1 || rr.right > vw + 1 || (!scrolled && (rr.top < -1 || rr.bottom > vh + 1))) add('inside', [rr.left, rr.top, rr.right, rr.bottom].map(Math.round).join(',') + ' in ' + vw + 'x' + vh);
  if (document.scrollingElement.scrollWidth > vw + 1) add('sideways', 'page ' + document.scrollingElement.scrollWidth);
  const els = [root, ...root.querySelectorAll('*')].filter((e) => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width > 2 && r.height > 2 && c.visibility !== 'hidden' && c.display !== 'none'; });
  const scrollsY = (e) => /(auto|scroll)/.test(getComputedStyle(e).overflowY) && e.scrollHeight > e.clientHeight + 1;
  // the visible part of a box: cut by every clipping ancestor and by the viewport
  const clip = (e) => { const r = e.getBoundingClientRect(); let t = Math.max(r.top, 0), b = Math.min(r.bottom, vh), l = Math.max(r.left, 0), rt = Math.min(r.right, vw);
    for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) { const c = getComputedStyle(p); if (c.overflowX !== 'visible' || c.overflowY !== 'visible') { const q = p.getBoundingClientRect(); t = Math.max(t, q.top); b = Math.min(b, q.bottom); l = Math.max(l, q.left); rt = Math.min(rt, q.right); } }
    return { t, b, l, r: rt, full: b - t >= r.height - 1 && rt - l >= r.width - 1 }; };
  const CONTROL = 'button, a[href], input:not([type=hidden]), select, textarea, [role=button], [role=tab], [role=switch]';
  for (const e of els) {
    const c = getComputedStyle(e);
    if (/(auto|scroll)/.test(c.overflowX) && e.scrollWidth > e.clientWidth + 1 && !/^(PRE|TEXTAREA|INPUT)$/.test(e.tagName)) add('sideways', label(e));
    if (scrollsY(e) && e !== root && e.tagName !== 'TEXTAREA') for (let p = e.parentElement; p && p !== root.parentElement; p = p.parentElement) if (scrollsY(p)) { add('nested-scroll', label(e) + ' in ' + label(p)); break; }
    if ([...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()) && e.tagName !== 'STYLE' && parseFloat(c.fontSize) > 0 && parseFloat(c.fontSize) < 11) add('text-11px', label(e) + ' ' + c.fontSize);
    if (e.tagName === 'IMG' && e.naturalWidth) { const r = e.getBoundingClientRect(); if (r.right > rr.right + 1 || r.left < rr.left - 1) add('image', label(e) + ' wider than the surface');
      else if (c.objectFit === 'fill' && Math.abs(r.width / r.height / (e.naturalWidth / e.naturalHeight) - 1) > 0.05) add('image', label(e) + ' stretched'); }
    if (e.matches(CONTROL) && !e.disabled && parseFloat(c.opacity) > 0.05 && c.pointerEvents !== 'none') {
      const v = clip(e); if (!v.full) continue;  // scrolled out of view, not covered
      const r = e.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
      const mine = (h) => h && (h === e || e.contains(h) || (h.closest('label') && h.closest('label').control === e));
      const hit = document.elementFromPoint(x, y);
      if (!mine(hit)) add('hit', label(e) + ' is under ' + (hit ? label(hit) : 'nothing'));
      else if (touch) for (const [dx, dy] of [[-21, 0], [21, 0], [0, -21], [0, 21]]) {
        const h = document.elementFromPoint(x + dx, y + dy), other = h && h.closest(CONTROL);
        if (other && !mine(h) && !other.contains(e)) { add('tap-44', label(e) + ' reaches ' + label(other)); break; } }
    }
  }
  const dlg = root.matches('[role=dialog], [role=alertdialog], [role=complementary], [role=group]') ? root : root.closest('[role=dialog], [role=alertdialog]') || root.querySelector('[role=dialog], [role=alertdialog], [role=form]');
  const named = dlg && (dlg.getAttribute('aria-label') || (dlg.getAttribute('aria-labelledby') || '').split(/\s+/).some((i) => document.getElementById(i)));
  if (!named) add('role-name', dlg ? 'no accessible name' : 'no dialog or landmark role');
  for (const a of document.getAnimations()) { const t = a.effect && a.effect.target; const moves = a.animationName || /^(transform|translate|scale|rotate|top|left|right|bottom|width|height)$/.test(a.transitionProperty || '');
    if (t && moves && a.playState === 'running' && (root === t || root.contains(t))) add('motion', label(t) + ' ' + (a.animationName || a.transitionProperty || '')); }
  return out;
}"""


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


def _context(browser, size):
    """A context for one size (the app's ~130 scripts load once per context); every page starts with empty storage."""
    width, height, scale, touch, _ = SIZES[size]
    ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=scale, has_touch=touch, reduced_motion="reduce", service_workers="block")
    ctx.add_init_script("try { localStorage.clear(); sessionStorage.clear(); } catch (_) {}")
    return ctx


def _start_load(ctx, base, ident):
    """A page with this surface's API answers in place and the app already loading: `goto` returns on commit, the load goes on while the caller works."""
    page = ctx.new_page()
    api = s.SURFACES[ident].get("api", {})
    if api:

        def answer(route):
            path = route.request.url.split("?")[0]
            for key in sorted(api, key=len, reverse=True):
                if (key.endswith("/") and key in path) or path.endswith(key):
                    return route.fulfill(status=200, content_type="application/json", body=json.dumps(api[key]))
            route.continue_()

        page.route("**/api/**", answer)
    page.goto(base + "/", wait_until="commit")
    return page


def _open_and_judge(page, ident, size):
    """{check: [detail, ...]} for one surface at one size, on a page `_start_load` opened for it."""
    spec = s.SURFACES[ident]
    width, _, _, touch, font = SIZES[size]
    try:
        page.wait_for_load_state("domcontentloaded")
        page.wait_for_function("() => window.OrwellWindowKit && window.uiModule && window.themeModule && window.sessionModule && window._orwellOnboardingMount", timeout=30000)
        page.evaluate("() => { window.__fitOnboarding = window._orwellOnboardingMount; }")
        assert ready(page), "the page never came free of its boot overlays"
        page.add_style_tag(content="#orwell-engine-status { display: none !important; }")  # there is no engine here; its banner is not a surface under test
        insets = LANDSCAPE_INSETS if size == "landscape" else (0, 0, 0, 0)
        if any(insets):
            emulate_insets(page)
        if font != 100:
            page.evaluate("(f) => { document.documentElement.style.fontSize = f + '%'; }", font)
        page.evaluate("() => { const m = document.getElementById('message'); if (m) m.focus(); }")
        root = spec.get("root", "#" + ident)
        page.evaluate(spec["open"])
        try:
            page.wait_for_function(_SHOWN, arg=root, timeout=8000)
        except Exception:
            return {"opens": ["never shown"]}
        frames(page, 20, max_ms=700)  # ORW-414: late content and the slot restack: 20 painted frames of the page's own clock, never longer than the 700 ms this replaced
        seen = None
        for _ in range(20):  # then until it stops moving: on a loaded runner the restack can land later, and a window measured in flight reads as off screen
            now = page.evaluate("(sel) => { const e = document.querySelector(sel); if (!e) return null; const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map(Math.round).join(); }", root)
            if now == seen:
                break
            seen = now
            page.wait_for_timeout(300)
        if not page.evaluate(_SHOWN, root):
            return {"opens": ["shown, then gone"]}
        got = page.evaluate(_MEASURE, [root, touch, list(insets)])
        page.keyboard.press("Escape")
        try:  # ORW-414: the window is gone and focus is back (the event), not a fixed 450 ms; the checks below still judge whatever state it reached
            page.wait_for_function("([sel, ids]) => !document.querySelector(sel) || getComputedStyle(document.querySelector(sel)).display === 'none' ? !!document.activeElement && ids.includes(document.activeElement.id) : false", arg=[root, ["message"] + spec.get("returns_to", [])], timeout=450)
        except Exception:
            pass
        if page.evaluate(_SHOWN, root):
            got["escape"] = ["still open after Escape"]
        elif not page.evaluate("(ids) => !!document.activeElement && ids.includes(document.activeElement.id)", ["message"] + spec.get("returns_to", [])):
            got["focus-return"] = ["focus did not return: " + page.evaluate("() => { const a = document.activeElement; return a ? (a.id || a.tagName) : 'none'; }")]
        return got
    finally:
        page.close()


def _known():
    with open(KNOWN_FILE, encoding="utf-8") as fh:
        return json.load(fh)


def judge_size(_browser, size):
    browser, base = _browser
    width = SIZES[size][0]
    found, detail = {}, {}
    only = os.environ.get("ORWELL_FIT_ONLY")
    idents = [i for i, spec in s.SURFACES.items() if not ((spec.get("phone_only") and width > 768) or (only and i not in only.split(",")))]
    # ORW-414: the next surface's page loads while this one is open (its fixed settle waits are the load's time). Two contexts take turns, so the page being
    # judged never shares storage with the page that is loading.
    contexts = [_context(browser, size), _context(browser, size)]
    loading = _start_load(contexts[0], base, idents[0]) if idents else None
    for n, ident in enumerate(idents):
        started = time.time()
        page, loading = loading, _start_load(contexts[(n + 1) % 2], base, idents[n + 1]) if n + 1 < len(idents) else None
        got = _open_and_judge(page, ident, size)
        if got:
            found[ident], detail[ident] = sorted(got), {k: v[:3] for k, v in got.items()}
        print("%s %s %.1fs %s" % (size, ident, time.time() - started, detail.get(ident, "ok")))
    for ctx in contexts:
        ctx.close()
    if os.environ.get("ORWELL_FIT_WRITE"):
        known = _known() if os.path.exists(KNOWN_FILE) else {}
        known[size] = found
        with open(KNOWN_FILE, "w", encoding="utf-8") as fh:
            json.dump({k: known[k] for k in SIZES if k in known}, fh, indent=1, sort_keys=False)
            fh.write("\n")
        return
    expected = _known().get(size, {})
    if only:
        expected = {k: v for k, v in expected.items() if k in only.split(",")}
    new = ["%s %s: %s" % (i, c, detail[i][c]) for i, checks in found.items() for c in checks if c not in expected.get(i, [])]
    gone = ["%s %s" % (i, c) for i, checks in expected.items() for c in checks if c not in found.get(i, [])]
    assert not new, "new fit failures at %s:\n  %s" % (size, "\n  ".join(new))
    assert not gone, "fixed at %s; delete from tests/fit_guard_known.json (it only shrinks):\n  %s" % (size, "\n  ".join(gone))


@pytest.mark.parametrize("size", ["phone-small", "phone", "tablet"])
def test_every_surface_fits(_browser, size):
    judge_size(_browser, size)
