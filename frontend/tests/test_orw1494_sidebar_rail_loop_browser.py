"""ORW-1494 - the rail icon sync must not feed itself (browser gate).

Measured on a phone-sized page: sidebar-layout.js `_rowVisible()` lifts and restores the `hidden` class on #sidebar to measure a row, and the MutationObserver that
queues the next `syncRailIcons()` watches #sidebar's own class. The phone starts with the sidebar hidden, so every pass queued the next one: 900 class mutations in
3 s and about 60% of the main thread (a profile named `_rowVisible`). The old code fails the mutation count below; the fix drops the sync's own toggles with
`takeRecords()`. Auto-marked ``browser`` by conftest (sync_playwright). Game build."""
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
               DATABASE_URL="sqlite:///" + os.path.join(tempfile.mkdtemp(prefix="orwell-1494-"), "app.db"))
    port = _free_port()
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port)], cwd=FRONTEND, env=env,
                            stdout=open(f"/tmp/fe-orw1494-{port}.log", "w"), stderr=subprocess.STDOUT)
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


_COUNT = """async () => {
  const sb = document.getElementById('sidebar');
  let m = 0;
  new MutationObserver((r) => { m += r.length; }).observe(sb, {attributes: true, attributeFilter: ['class', 'style'], subtree: true});
  await new Promise((r) => setTimeout(r, 2500));
  return {hidden: sb.classList.contains('hidden'), mutations: m};
}"""


@pytest.mark.parametrize("size", [(390, 844), (1440, 900)])
def test_the_rail_sync_does_not_mutate_the_sidebar_forever(_app, size):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--disable-dev-shm-usage"])
        page = browser.new_page(viewport={"width": size[0], "height": size[1]})
        page.goto(_app, wait_until="domcontentloaded")
        page.wait_for_timeout(4000)
        out = page.evaluate(_COUNT)
        browser.close()
    assert out["mutations"] <= 4, out  # settled: nothing but an occasional real change (the old loop made hundreds)
