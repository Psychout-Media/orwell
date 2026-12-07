"""ORW-1411: on iOS the keyboard shrinks only the visual viewport. Emulated that way (layout viewport unchanged, visualViewport shrunk, its resize event), the composer and a sheet's field stay above
the keyboard, and everything returns when it closes. Auto-marked ``browser`` by conftest. No names: roles only."""
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

import pytest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

from _ports import free_port as _free_port


@pytest.fixture(scope="module")
def _app():
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except Exception:
        pytest.skip("playwright not installed")
    tmp = tempfile.mkdtemp(prefix="orwell-1411-")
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


_KEYBOARD = """(h) => {
  const vv = window.visualViewport;
  if (h) Object.defineProperty(vv, 'height', { configurable: true, get: () => h }); else delete vv.height;
  vv.dispatchEvent(new Event('resize'));
}"""
_BOTTOM = "(sel) => Math.round(document.querySelector(sel).getBoundingClientRect().bottom)"


@pytest.mark.parametrize("width,height", [(390, 844), (375, 667)], ids=["phone", "phone-small"])
def test_the_composer_and_a_sheet_stay_above_the_keyboard(_app, width, height):
    from playwright.sync_api import sync_playwright
    from _no_engine_page import ready

    visible = int(height * 0.6)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": height}, has_touch=True)
        page.goto(_app, wait_until="domcontentloaded")
        ready(page)
        page.wait_for_function("() => !!window.OrwellWindow || !!document.querySelector('#message')")
        before = page.evaluate(_BOTTOM, "#message")
        page.focus("#message")
        page.evaluate(_KEYBOARD, visible)
        page.wait_for_timeout(300)
        composer = page.evaluate(_BOTTOM, "#message")
        page.evaluate(_KEYBOARD, 0)
        page.evaluate("document.querySelector('#message').blur()")
        page.wait_for_timeout(300)
        after = page.evaluate(_BOTTOM, "#message")

        from _settings_open import open_settings_deterministically
        open_settings_deterministically(page)
        page.wait_for_timeout(600)
        page.evaluate("""() => { const i = document.createElement('input'); i.id = 'kb-probe'; document.querySelector('#settings-modal .ow-body').appendChild(i); i.focus(); }""")
        page.evaluate(_KEYBOARD, visible)
        page.wait_for_timeout(500)
        sheet = page.evaluate(_BOTTOM, "#settings-modal .ow-window, #settings-modal.ow-window")
        browser.close()

    assert composer <= visible + 1, (composer, visible)
    assert abs(after - before) <= 1, (before, after)
    assert sheet <= visible + 1, (sheet, visible)
