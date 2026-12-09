"""ORW-1494 item 3: the default theme keeps a stated frame budget while the conversation scrolls and streams (browser gate).

Headless SOFTWARE rendering, so the limits are coarse on purpose: they catch a layer that makes the default many times
heavier (a live SVG refraction on a scrolling surface, a nested blur), not a 5 ms drift. Real-GPU numbers stay with
scripts/glass_perf_probe.py on a device. The default is the light wallpaper; the rich one is only a choice.
Auto-marked ``browser`` by conftest (sync_playwright). Game build."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

import pytest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("glass_perf_probe", os.path.join(FRONTEND, "scripts", "glass_perf_probe.py"))
probe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(probe)

from _ports import free_port as _free_port

FRAMES = 90
# max single frame (ms) and long main-thread tasks allowed on the default theme, per viewport. Measured software-rendered
# on a loaded box: phone max 180-290, laptop max about 650. The limits sit at about twice that.
BUDGET = {"phone": {"max_ms": 700, "long_tasks": 0}, "laptop": {"max_ms": 1400, "long_tasks": 6}}


@pytest.fixture(scope="module")
def _app():
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except Exception:
        pytest.skip("playwright not installed")
    env = dict(os.environ, ORWELL_GAME_BUILD="1", AUTH_ENABLED="false", LOCALHOST_BYPASS="true",
               DATABASE_URL="sqlite:///" + os.path.join(tempfile.mkdtemp(prefix="orwell-1494b-"), "app.db"))
    port = _free_port()
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port)], cwd=FRONTEND, env=env,
                            stdout=open(f"/tmp/fe-orw1494b-{port}.log", "w"), stderr=subprocess.STDOUT)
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


@pytest.mark.parametrize("view", ["phone", "laptop"])
def test_default_theme_stays_inside_the_frame_budget_while_the_chat_scrolls(_app, view):
    from playwright.sync_api import sync_playwright

    w, h = probe.VIEWPORTS[view]
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"chromium unavailable: {e}")
        page = browser.new_context(viewport={"width": w, "height": h}).new_page()
        page.goto(_app + "/", wait_until="load")
        page.wait_for_timeout(2000)
        assert page.evaluate("() => !document.body.classList.contains('wallpaper-rich')"), "the default is the light wallpaper"
        # a loaded box stalls one run now and then; a real regression is over the budget on every run, so the best of three counts
        runs = [probe.summarise(*(lambda d: (d["frames"], d["long"]))(page.evaluate(probe.MEASURE_JS, [FRAMES]))) for _ in range(3)]
        browser.close()
    lim = BUDGET[view]
    ok = [r for r in runs if r["long_tasks"] <= lim["long_tasks"] and r["max_ms"] <= lim["max_ms"]]
    assert ok, f"{view}: every run was over the budget {lim}: {runs}"
