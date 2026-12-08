"""ORW-1407: on a phone every window opens as a sheet, the sidebar drawer closes first, and a labelled close control is visible.
Auto-marked ``browser`` by conftest. No names: roles only."""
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
    tmp = tempfile.mkdtemp(prefix="orwell-1407-")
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


_OPEN = """() => {
  const bar = document.getElementById('sidebar'); bar.classList.remove('hidden');
  const w = window.OrwellWindowKit.create({ id: 't-win', title: 'Test window', content: 'text' }); w.open();
  const close = w.el.querySelector('[aria-label*="lose" i]');
  return { sheet: w.el.hasAttribute('data-ow-sheet-mode'), drawerClosed: bar.classList.contains('hidden'),
           close: !!(close && close.getClientRects().length) };
}"""


@pytest.mark.parametrize("width,height,sheet", [(390, 844, True), (375, 667, True), (1280, 800, False)], ids=["phone", "phone-small", "desktop"])
def test_an_ordinary_window_is_a_sheet_on_a_phone_and_closes_the_drawer(_app, width, height, sheet):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser, page = _page(p, _app, width, height)
        page.wait_for_function("() => !!window.OrwellWindowKit")
        out = page.evaluate(_OPEN)
        browser.close()

    assert out["sheet"] is sheet and out["close"], out
    assert out["drawerClosed"] is sheet, out
