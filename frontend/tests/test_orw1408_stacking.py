"""ORW-1408: whichever of a sheet and a dialog opened later is on top, however long the session has run, and both stay under the banner tier.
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
    tmp = tempfile.mkdtemp(prefix="orwell-1408-")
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


_RUN = """async () => {
  const z = (el) => parseInt(el.style.zIndex, 10) || 0;
  // a long session: a window raised many hundred times
  const w = window.OrwellWindowKit.create({ id: 't-win', title: 'window', content: 'x' }); w.open();
  for (let i = 0; i < 12000; i++) w.raise();
  const out = {};
  let n = 0; const sheet = () => window.OrwellSheetKit.create({ id: 't-sheet' + (n++), title: 'sheet', content: 'x' });
  const modal = () => window.OrwellWindowKit.create({ id: 't-modal', title: 'dialog', content: 'x', modal: true, sheet: false });
  let s = sheet(); s.open(); let m = modal(); m.open();
  out.modalAfterSheet = z(m.el) > z(s.el);
  out.modalZ = z(m.el);
  m.destroy(); s.dismiss('api');
  m = modal(); m.open(); s = sheet(); s.open();
  out.sheetAfterModal = z(s.el) > z(m.el);
  out.sheetZ = z(s.el);
  s.dismiss('api'); m.destroy();
  // the ladder renormalizes before it reaches the banners
  let high = 0; for (let i = 0; i < 12000; i++) high = Math.max(high, window._owNextModalZ());
  out.high = high;
  return out;
}"""


def test_the_later_of_a_sheet_and_a_dialog_is_on_top_after_a_long_session(_app):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser, page = _page(p, _app, 390, 844)
        page.wait_for_function("() => !!window.OrwellSheetKit && !!window.OrwellWindowKit")
        out = page.evaluate(_RUN)
        browser.close()

    assert out["modalAfterSheet"] and out["sheetAfterModal"], out
    assert out["modalZ"] < 11000 and out["sheetZ"] < 11000 and out["high"] <= 10901, out
