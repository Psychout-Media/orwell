"""ORW-993 (prod regression, Ryne's game 11-30) - the cast card and knowledge windows still clipped on a TV.

The first fix (#3325/#3341) passed its gate because its stub answered the dossier fetch instantly. In the live
game the fetch lands AFTER the window opens, and two kit defects remained:
  * orwellWindow._reclamp shrank a freshly opened window to its content's max-content width, which is tiny while
    the content is still loading, so the window dropped to its 240 px minimum; the portrait (head min-width ~320)
    then sat wider than the window body and its right edge was cut off.
  * style.css `.ow-window .ow-body { overflow: auto }` (0,2,0) beat the kit's `.ow-body { overflow-x: hidden }`,
    so every kit window still had a sideways scrollbar.
This gate delays the dossier answer (like production) and asserts, per size (1280x720, 1920x1080, 3840x2160,
iPhone 390x844 at 3x): body scrollWidth <= clientWidth, computed overflow-x is hidden, the window rect is inside the
viewport, and the portrait / photo rects are inside their container and the body. Fails on main.
"""
import json
import time

import pytest

from test_orw993_window_fit_browser import _app, _DOSSIER, _MEASURE, _check  # noqa: F401  (fixture + shared probe)

CASES = [(1280, 720, 1, False), (1920, 1080, 1, False), (3840, 2160, 1, False), (390, 844, 3, True)]


def _late(route):
    time.sleep(0.6)  # production latency: the window is open and clamped before the content exists
    route.fulfill(status=200, content_type="application/json", body=json.dumps(_DOSSIER))


@pytest.mark.parametrize("vw,vh,dsf,touch", CASES)
def test_cast_card_and_knowledge_fit_when_content_arrives_late(_app, vw, vh, dsf, touch):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=dsf, has_touch=touch, is_mobile=touch)
        page = ctx.new_page()
        page.route("**/api/orwell/dossier/*", _late)
        page.goto(_app, wait_until="domcontentloaded")
        page.wait_for_function("() => window.OrwellDossier && window.OrwellWindowKit && window.OrwellSlots")
        page.evaluate("() => window.OrwellDossier.open('hg1')")
        page.wait_for_selector("#orwell-dossier #od-name:not(:empty)", timeout=15000)
        page.wait_for_timeout(500)
        res = page.evaluate(_MEASURE, "orwell-dossier")
        _check(res, f"cast card {vw}x{vh}")
        extra = page.evaluate("""() => { const w = document.getElementById('orwell-dossier'); const b = w.querySelector('.ow-body');
          const po = w.querySelector('.od-portrait').getBoundingClientRect(); const br = b.getBoundingClientRect();
          return { ox: getComputedStyle(b).overflowX, poRight: po.right, poLeft: po.left, bodyRight: br.right + 0.5, bodyLeft: br.left - 0.5 }; }""")
        assert extra["ox"] == "hidden", f"{vw}x{vh}: overflow-x is {extra['ox']}"
        assert extra["poRight"] <= extra["bodyRight"] and extra["poLeft"] >= extra["bodyLeft"], f"{vw}x{vh}: portrait outside the body {extra}"
        opened = page.evaluate("() => { const b = document.getElementById('sidebar-memory-btn'); if (!b) return false; b.click(); return true; }")
        if opened:
            page.wait_for_selector("#orwell-memory", timeout=15000)
            page.wait_for_timeout(400)
            _check(page.evaluate(_MEASURE, "orwell-memory"), f"knowledge {vw}x{vh}")
            ox = page.evaluate("() => getComputedStyle(document.querySelector('#orwell-memory .ow-body')).overflowX")
            assert ox == "hidden", f"knowledge {vw}x{vh}: overflow-x is {ox}"
        browser.close()
