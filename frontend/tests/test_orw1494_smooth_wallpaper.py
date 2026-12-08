"""ORW-1494 - the default wallpaper runs no live filter on its two full-screen layers (about 10x the frame rate when measured); Rich puts them back and is remembered.
Auto-marked ``browser``. Game build."""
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
    env = dict(os.environ, ORWELL_GAME_BUILD="1", AUTH_ENABLED="false", LOCALHOST_BYPASS="true",
               PLAYWRIGHT_BROWSERS_PATH=os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/opt/pw-browsers"),
               DATABASE_URL="sqlite:///" + os.path.join(tempfile.mkdtemp(prefix="orwell-1494w-"), "app.db"))
    port = _free_port()
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port)], cwd=FRONTEND, env=env,
                            stdout=open(f"/tmp/fe-orw1494w-{port}.log", "w"), stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    for _ in range(600):
        if proc.poll() is not None:
            pytest.skip("uvicorn exited early")
        try:
            urllib.request.urlopen(base + "/openapi.json", timeout=2)
            break
        except Exception:
            time.sleep(0.2)
    else:
        proc.terminate()
        pytest.skip("server never became ready")
    yield base
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()


_FILTERS = """() => {
  let el = document.querySelector('.login-bg-gradient');
  if (!el) { el = document.createElement('div'); el.className = 'login-bg-gradient'; document.body.appendChild(el); }
  return [getComputedStyle(el, '::before').filter, getComputedStyle(el, '::after').filter, getComputedStyle(el, '::after').mixBlendMode];
}"""


def test_light_is_the_default_and_rich_is_a_remembered_choice(_app):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--disable-dev-shm-usage"])
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(_app, wait_until="domcontentloaded")
        page.wait_for_function("() => document.getElementById('theme-wallpaper-detail')?.dataset.bound === '1'", timeout=60000)
        assert page.evaluate(_FILTERS) == ["none", "none", "normal"]
        page.evaluate("() => document.querySelector('#theme-wallpaper-detail [data-wallpaper=rich]').click()")
        before, after, blend = page.evaluate(_FILTERS)
        assert "blur(54px)" in before and "blur(30px)" in after and blend == "screen"
        page.reload(wait_until="domcontentloaded")
        page.wait_for_function("() => document.body.classList.contains('wallpaper-rich')", timeout=60000)
        assert page.evaluate("() => document.querySelector('#theme-wallpaper-detail [data-wallpaper=rich]').getAttribute('aria-pressed')") == "true"
        browser.close()
