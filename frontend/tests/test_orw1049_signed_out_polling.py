"""ORW-1049 - a logged-out admin status page stops polling on the first 401, says so, and resumes when the tab is looked at again and the probe is answered."""
import importlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ahr = importlib.import_module("routes.admin_health_routes")
pytestmark = pytest.mark.browser
ORIGIN = "http://admin.test"


def _html():
    app = FastAPI()
    app.include_router(ahr.setup_admin_status_page())
    r = TestClient(app).get("/admin/status")
    assert r.status_code == 200 and "signed-out" in r.text, r.text[:200]
    return r.text


def test_the_first_401_stops_every_poller_and_shows_the_banner(monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "false")
    from playwright.sync_api import sync_playwright
    html = _html()
    hits = {"n": 0, "live": False}
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"chromium unavailable: {e}")
        page = browser.new_page()

        def handle(route):
            url = route.request.url
            if url == ORIGIN + "/admin/status":
                return route.fulfill(status=200, content_type="text/html", body=html)
            hits["n"] += 1
            return route.fulfill(status=200 if hits["live"] else 401, content_type="application/json", body="{}")

        page.route(ORIGIN + "/**", handle)
        page.goto(ORIGIN + "/admin/status", wait_until="load")
        page.wait_for_function("() => document.getElementById('signed-out').style.display !== 'none'", timeout=10000)
        before = hits["n"]
        page.wait_for_timeout(5500)  # the 2 s and 10 s pollers would each have fired again by now
        assert hits["n"] == before, "no poller sends another read once signed out"
        # looked at again while still signed out: ONE probe, still 401 -> stays stopped
        page.evaluate("() => window.dispatchEvent(new Event('focus'))")
        page.wait_for_timeout(500)
        assert hits["n"] == before + 1
        assert page.evaluate("() => document.getElementById('signed-out').style.display") != "none"
        browser.close()
