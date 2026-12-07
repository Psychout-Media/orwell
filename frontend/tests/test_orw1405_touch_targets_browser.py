"""ORW-1405: touch targets on iPhone / iPad, proven by real hit-testing in headless chromium.

On main a tap on a window's red Close dot minimized it and a tap on Minimize docked it: both themes draw the
controls as 12px discs 8px apart, so their 44px hit regions overlapped. On a coarse pointer the discs now sit
32px apart, show their glyphs without hover, and unavailable lights are not shown; the Theme tabs, the Glass/Flat
control, the Cast "Compact pin" and "Peek" are at least 44x44.
"""
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

import pytest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(FRONTEND, "scripts"))

from _no_engine_page import ready  # noqa: E402
from _ports import free_port  # noqa: E402

TITLE = "What You Know About Everyone"


@pytest.fixture(scope="module")
def _app():
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except Exception:
        pytest.skip("playwright not installed")
    tmp = tempfile.mkdtemp(prefix="orwell-1405-")
    env = dict(os.environ, ORWELL_GAME_BUILD="1", AUTH_ENABLED="false", LOCALHOST_BYPASS="true",
               DATABASE_URL="sqlite:///" + os.path.join(tmp, "app.db"))
    port = free_port()
    log = open(os.path.join(tmp, "fe.log"), "w")
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port)],
                            cwd=FRONTEND, env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(600):
            assert proc.poll() is None, f"uvicorn exited early; see {tmp}/fe.log"
            try:
                urllib.request.urlopen(base + "/openapi.json", timeout=2)
                break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError("server never became ready")
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture(scope="module")
def _browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser
        browser.close()


def _page(browser, base, size, tier):
    ctx = browser.new_context(viewport={"width": size[0], "height": size[1]}, has_touch=True, is_mobile=True)
    page = ctx.new_page()
    page.goto(base, wait_until="domcontentloaded")
    ready(page)
    page.wait_for_function("() => !!window.OrwellWindowKit && !!window._orwellCastEnsure")
    if tier == "flat":
        page.evaluate("() => document.body.classList.remove('theme-frosted')")
    return ctx, page


def _open_probe(page, wid="orw1405-probe"):
    """A floating window with all three controls live, as the dossier / retrospective windows have."""
    page.evaluate("""([wid, title]) => {
      window._clicked = [];
      if (window._probe) window._probe.destroy();
      window._probe = window.OrwellWindowKit.create({ id: wid, title, minimizable: true, dockable: true,
        closable: true, sheet: false, content: '<p>body</p>' });
      window._probe.open();
      window._probe.el.addEventListener('click', (e) => window._clicked.push(e.target.className.split(' ')[0]), true);
    }""", [wid, TITLE])
    page.wait_for_timeout(450)


def _centre(page, selector):
    box = page.locator(selector).bounding_box()
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


@pytest.mark.parametrize("tier", ["glass", "flat"])
@pytest.mark.parametrize("size", [(390, 844), (820, 1180)], ids=["iphone", "ipad"])
def test_every_window_control_takes_its_own_tap(_app, _browser, size, tier):
    from responsive_matrix import KIT_CONTROL_HIT_JS

    ctx, page = _page(_browser, _app, size, tier)
    try:
        _open_probe(page)
        assert page.locator("#orw1405-probe .ow-controls button:visible").count() == 3
        assert page.evaluate(KIT_CONTROL_HIT_JS) == []
        hidden_glyphs = page.evaluate("""() => [...document.querySelectorAll('#orw1405-probe .ow-controls button')]
          .filter(b => getComputedStyle(b, '::before').color === 'rgba(0, 0, 0, 0)').map(b => b.className)""")
        assert hidden_glyphs == [], "a touch screen has no hover: every light shows its glyph"

        # a real finger tap on the centre of each light reaches that light (each tap re-homes or closes the
        # window, so a fresh one is opened every time; a dockable window's Minimize docks it by design, #573)
        for light in ("ow-close", "ow-min", "ow-dock"):
            wid = "orw1405-" + light  # its own id: a dock choice persists per window
            _open_probe(page, wid)
            page.touchscreen.tap(*_centre(page, f"#{wid} .{light}"))
            page.wait_for_function("() => window._clicked.length > 0", timeout=4000)
            assert page.evaluate("window._clicked") == [light]
            page.wait_for_timeout(300)
        page.evaluate("() => window._probe.destroy()")

        page.evaluate("() => window._orwellCastEnsure()")
        page.wait_for_selector("#orwell-cast #oc-pin")
        page.wait_for_timeout(450)
        assert page.evaluate(KIT_CONTROL_HIT_JS) == []
        pin = page.locator("#oc-pin").bounding_box()
        assert pin["height"] >= 44 and pin["width"] >= 44, pin
    finally:
        ctx.close()


@pytest.mark.parametrize("tier", ["glass", "flat"])
@pytest.mark.parametrize("size", [(390, 844), (820, 1180)], ids=["iphone", "ipad"])
def test_theme_window_targets_are_44px(_app, _browser, size, tier):
    from responsive_matrix import KIT_CONTROL_HIT_JS

    ctx, page = _page(_browser, _app, size, tier)
    try:
        page.evaluate("async () => { (await import('/static/js/theme.js')).openPopup(); }")
        page.wait_for_selector("#theme-modal #theme-tabs")
        page.wait_for_timeout(450)
        assert page.evaluate(KIT_CONTROL_HIT_JS) == []
        # an unavailable light is not drawn on touch
        assert page.locator("#theme-modal .ow-controls button[disabled]:visible").count() == 0
        small = page.evaluate("""() => [...document.querySelectorAll(
            '#theme-tabs .admin-tab, #theme-glass-tier-quick button, #theme-modal .ow-titlebar-accessory')]
          .filter(e => e.offsetWidth > 0 && (e.offsetWidth < 44 || e.offsetHeight < 44))
          .map(e => e.textContent.trim() + ' ' + e.offsetWidth + 'x' + e.offsetHeight)""")
        assert small == []
    finally:
        ctx.close()
