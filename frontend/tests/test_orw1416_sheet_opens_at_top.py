"""ORW-1416: a phone sheet opens at the TOP of its content, with motion on and off. Focus moved into a sheet that is still sliding up scrolled its body to the end (Settings showed only its last row).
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
    tmp = tempfile.mkdtemp(prefix="orwell-1416-")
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


@pytest.mark.parametrize("motion", ["no-preference", "reduce"])
@pytest.mark.parametrize("width,height", [(390, 844), (375, 667)], ids=["phone", "phone-small"])
def test_settings_opens_at_the_top(_app, width, height, motion):
    from playwright.sync_api import sync_playwright
    from _settings_open import open_settings_deterministically

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": height}, reduced_motion=motion, has_touch=True)
        page.goto(_app, wait_until="domcontentloaded")
        open_settings_deterministically(page)
        page.wait_for_selector("#settings-modal [data-settings-tab].active", state="attached", timeout=8000)
        page.wait_for_timeout(900)  # past the sheet's rise-in and any scroll the focus caused
        m = page.evaluate("""() => {
          const root = document.getElementById('settings-modal');
          const scrolled = [...root.querySelectorAll('*'), root].filter(e => e.scrollTop > 1).map(e => (e.id || e.className) + ':' + Math.round(e.scrollTop));
          const tab = root.querySelector('[data-settings-tab].active') || root.querySelector('[data-settings-tab]');
          const r = tab.getBoundingClientRect(), hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
          return { scrolled, tabOnScreen: !!hit && (hit === tab || tab.contains(hit)) };
        }""")
        browser.close()

    assert not m["scrolled"] and m["tabOnScreen"], m
