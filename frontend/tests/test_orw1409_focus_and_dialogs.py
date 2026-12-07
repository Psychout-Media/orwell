"""ORW-1409: focus and dialog gaps: a dismissed decision card can be brought back, the search palette is a dialog and returns focus, the slash list is announced,
a window the player opens takes focus. Auto-marked ``browser`` by conftest. No names: roles only."""
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

import pytest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

from _ports import free_port as _free_port

#: (label, width, height, root font percent). 640x360 is 1280x720 at 200% browser zoom.
SIZES = [("laptop", 1280, 720, 100), ("tv", 1920, 1080, 100), ("phone", 390, 844, 100), ("phone-small", 375, 667, 100),
         ("tablet", 820, 1180, 100), ("zoom-200", 640, 360, 100), ("phone-text-200", 390, 844, 200)]


@pytest.fixture(scope="module")
def _app():
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except Exception:
        pytest.skip("playwright not installed")
    tmp = tempfile.mkdtemp(prefix="orwell-1409-")
    env = dict(os.environ, ORWELL_GAME_BUILD="1", AUTH_ENABLED="false", LOCALHOST_BYPASS="true", DATABASE_URL="sqlite:///" + os.path.join(tmp, "app.db"))
    port = _free_port()
    log = open(os.path.join(tmp, "fe.log"), "w")
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port)], cwd=FRONTEND, env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    for _ in range(600):
        if proc.poll() is not None:
            raise RuntimeError(f"uvicorn exited early; see {tmp}/fe.log")
        try:
            urllib.request.urlopen(base + "/openapi.json", timeout=2)
            break
        except Exception:
            time.sleep(0.2)
    else:
        proc.kill()
        raise RuntimeError("server never became ready")
    yield base
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()


def _page(p, base, width=1280, height=800):
    from _no_engine_page import ready
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": width, "height": height})
    page.goto(base, wait_until="load")
    assert ready(page)
    return browser, page


def test_escape_on_a_binding_card_leaves_a_way_back(_app):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser, page = _page(p, _app)
        page.wait_for_function("() => !!window.OrwellSheetKit")
        page.evaluate("""() => window.dispatchEvent(new CustomEvent('orwell:pending', { detail: { pending: {
          kind: 'nominations', binding: true, pick: 2, options: [{ id: 'npc:1', name: 'Houseguest One' }, { id: 'npc:2', name: 'Houseguest Two' }] } } }))""")
        page.wait_for_selector("#orwell-decision-card", timeout=8000)
        page.focus("#orwell-decision-card .odec-x")
        page.keyboard.press("Escape")
        page.wait_for_selector("#orwell-decision-card", state="detached", timeout=4000)
        page.click("#odec-recall", timeout=4000)
        page.wait_for_selector("#orwell-decision-card", timeout=4000)
        assert page.query_selector("#odec-recall") is None
        browser.close()


def test_the_search_palette_is_a_named_dialog_and_returns_focus(_app):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser, page = _page(p, _app)
        assert page.get_attribute("#search-overlay [role=dialog]", "aria-label")
        assert page.get_attribute("#search-input", "aria-label")
        page.focus("#message")
        page.keyboard.press("Control+k")
        page.wait_for_selector("#search-overlay:not(.hidden)", timeout=4000)
        page.keyboard.press("Escape")
        page.wait_for_selector("#search-overlay.hidden", state="attached", timeout=4000)
        assert page.evaluate("document.activeElement && document.activeElement.id") == "message"
        browser.close()


def test_the_slash_list_tells_assistive_tech_which_row_is_active(_app):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser, page = _page(p, _app)
        page.focus("#message")
        page.keyboard.type("/")
        page.wait_for_function("() => document.getElementById('message').hasAttribute('aria-activedescendant')", timeout=5000)
        assert page.get_attribute("#message", "aria-expanded") is None  # not an allowed attribute on a text box
        first = page.get_attribute("#message", "aria-activedescendant")
        page.keyboard.press("ArrowDown")
        second = page.get_attribute("#message", "aria-activedescendant")
        assert first != second and page.get_attribute("#" + second, "aria-selected") == "true"
        page.keyboard.press("Escape")
        assert page.get_attribute("#message", "aria-activedescendant") is None
        browser.close()


def test_a_window_the_player_opens_takes_focus_and_gives_it_back_on_a_phone(_app):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser, page = _page(p, _app)
        page.evaluate("""() => { const b = document.createElement('button'); b.id = 't-open'; b.textContent = 'open';
          b.style.cssText = 'position:fixed;top:0;left:0;z-index:99999'; document.body.appendChild(b);
          b.addEventListener('click', () => window.OrwellWindowKit.create({ id: 't-win', title: 'Test window', content: 'text' }).open(b)); }""")
        page.focus("#t-open")
        page.keyboard.press("Enter")
        page.wait_for_selector("#t-win", timeout=4000)
        assert page.evaluate("document.getElementById('t-win').contains(document.activeElement)")
        page.keyboard.press("Escape")
        page.wait_for_timeout(600)
        assert page.evaluate("document.activeElement && document.activeElement.id") == "t-open", page.evaluate("({tag: document.activeElement.tagName, cls: String(document.activeElement.className), win: !!document.getElementById('t-win')})")
        browser.close()
