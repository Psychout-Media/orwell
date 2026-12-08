"""ORW-1410: no UI text under Apple's 11px floor on a phone, and the player's own larger text setting reaches the page (the root is a percent of it, not a fixed px size).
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


@pytest.fixture(scope="module")
def _app():
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except Exception:
        pytest.skip("playwright not installed")
    tmp = tempfile.mkdtemp(prefix="orwell-1410-")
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


_SIZES = """() => {
  const probe = document.createElement('span'); probe.style.fontSize = 'var(--fs-2xs)'; probe.textContent = 'x'; document.body.appendChild(probe);
  const floor = parseFloat(getComputedStyle(probe).fontSize); probe.remove();
  return { floor, root: parseFloat(getComputedStyle(document.documentElement).fontSize) };
}"""


@pytest.mark.parametrize("width,height", [(375, 667), (390, 844)], ids=["phone-small", "phone"])
def test_the_floor_is_11px_and_a_larger_user_setting_reaches_the_page(_app, width, height):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        got = {}
        for default in (16, 20):
            page = browser.new_page(viewport={"width": width, "height": height})
            cdp = page.context.new_cdp_session(page)
            cdp.send("Page.enable")
            cdp.send("Page.setFontSizes", {"fontSizes": {"standard": default}})
            page.goto(_app, wait_until="load")
            got[default] = page.evaluate(_SIZES)
            page.close()
        browser.close()

    assert got[16]["floor"] >= 11, got
    assert got[20]["root"] >= got[16]["root"] * 1.2, got
