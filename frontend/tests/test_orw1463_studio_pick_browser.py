"""ORW-1463 (with ORW-1455), in a real Chromium against the real app: the generate response is lost (dropped by the
browser, or a 504 from the request-timeout middleware), the options still show, ONE tap on an option saves exactly that
option, and no new generate request is ever sent (so no image is bought). "Generate 3 more" is the only thing that asks
for more, and it says how many options the page has shown. Roles only; the server's studio routes are stubbed so the
page's own behaviour is what is measured.
"""
import json
import time
from urllib.parse import parse_qs, urlparse

import pytest

from test_orw1204_waits_browser import Held, _app_stubs, _boot_app, _json, _open, _stop

_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360f8cf000000030101007c5c6b1d0000000049454e44ae426082")
_OPTS = [{"index": i, "v": f"v{i}", "ref": f"/api/orwell/portrait/studio/candidate/{i}?v=v{i}"} for i in range(3)]


@pytest.fixture(scope="module")
def base():
    proc, url = _boot_app(False)
    yield url
    _stop(proc)


@pytest.fixture(scope="module")
def browser():
    from _chromium import chromium_path
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        kw = {"args": ["--no-sandbox"]}
        path = chromium_path()
        if path:
            kw["executable_path"] = path
        b = pw.chromium.launch(**kw)
        yield b
        b.close()


@pytest.fixture()
def page(browser):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    pg = ctx.new_page()
    yield pg
    ctx.close()


class Studio:
    """The server side of the studio as the page sees it: intake status, option images, finalize."""

    def __init__(self, pg):
        self.status = {"present": True, "mode": "reference", "finalized": False, "generating": False,
                       "candidates": 0, "options": [], "job": None}
        self.finals = []
        pg.route("**/api/orwell/portrait/intake", self._intake)
        pg.route("**/api/orwell/portrait/library*", lambda r: r.fulfill(**_json({"headshots": []})))
        pg.route("**/api/orwell/portrait/studio/candidate/*", lambda r: r.fulfill(status=200, content_type="image/png", body=_PNG))
        pg.route("**/api/orwell/portrait/studio/finalize", self._finalize)
        self.gen = Held(pg, "**/api/orwell/portrait/studio/generate*")

    def _intake(self, r):
        if r.request.method == "GET":
            r.fulfill(**_json(self.status))
        else:
            r.fulfill(**_json({"ok": True}))

    def _finalize(self, r):
        self.finals.append(json.loads(r.request.post_data or "{}"))
        self.status.update(finalized=True, candidates=0, options=[])
        r.fulfill(**_json({"ok": True, "finalized": True}))

    def options_made(self):
        self.status.update(generating=False, candidates=3, options=_OPTS, job={"state": "done", "made": 3, "failed": 0, "total": 3})


def _mount(pg, base):
    _app_stubs(pg)
    s = Studio(pg)
    _open(pg, base, wait="window.OrwellHeadshotStudio")
    pg.evaluate("() => { const d = document.createElement('div'); d.id = 'hs-host'; document.body.appendChild(d); window.OrwellHeadshotStudio.mount(d, {}); }")
    pg.wait_for_selector("#hs-studio:not([disabled])", timeout=10000)
    return s


def _gen_queries(s):
    return [parse_qs(urlparse(r.request.url).query) for r in s.gen.q]


@pytest.mark.parametrize("lost", ["dropped", "504"])
def test_a_lost_generate_answer_then_one_tap_saves_that_option_and_buys_nothing(page, base, lost):
    s = _mount(page, base)
    page.click("#hs-studio")
    s.gen.wait(page)
    assert _gen_queries(s)[0].get("reuse") == ["1"]      # the first make never asks for MORE images
    s.options_made()                                     # the server made the three options...
    if lost == "dropped":
        s.gen.abort()                                    # ...but the phone dropped the answer
    else:
        s.gen.ok({"detail": "Request exceeded 45s timeout"}, 504)
    page.wait_for_function("() => document.querySelectorAll('#hs-host button.hs-cand').length === 3", timeout=10000)
    page.tap("#hs-host button.hs-cand[data-i='1']")
    t0 = time.time()
    while not s.finals and time.time() - t0 < 5:
        page.wait_for_timeout(50)
    assert s.finals == [{"index": 1, "v": "v1"}]         # exactly the option tapped
    page.wait_for_timeout(2500)                          # past a poll cycle: nothing else is asked for
    assert s.gen.n == 1, "a new generate was sent without the player asking"
    assert len(s.finals) == 1


def test_generate_3_more_is_the_only_way_to_more_images_and_says_what_the_page_has_shown(page, base):
    s = _mount(page, base)
    page.click("#hs-studio")
    s.gen.wait(page)
    s.options_made()
    s.gen.ok({"state": "done", "generating": False, "generated": 3, "candidates": _OPTS, "job": s.status["job"]})
    page.wait_for_function("() => document.querySelectorAll('#hs-host button.hs-cand').length === 3", timeout=10000)
    page.wait_for_timeout(2500)
    assert s.gen.n == 1
    page.tap("#hs-more")
    s.gen.wait(page)                                     # the answered first request left the queue
    assert s.gen.n == 2
    q = _gen_queries(s)[0]
    assert q.get("more") == ["1"] and q.get("seen") == ["3"] and q.get("rid")
    # while the three new options are being made the old ones stay on screen and "Generate 3 more" is off
    s.status.update(generating=True, job={"state": "running", "made": 0, "failed": 0, "total": 3})
    s.gen.ok({"state": "running", "generating": True, "generated": 3, "candidates": _OPTS, "job": s.status["job"]})
    page.wait_for_selector("#hs-more[disabled]", timeout=5000)
    assert page.eval_on_selector_all("#hs-host button.hs-cand", "els => els.length") == 3
