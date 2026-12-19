"""ORW-1004 - on a TV (1920x1080 at 100% and at 150% zoom) both cast strips show every face: the premiere strip in the House panel and the
who-is-here strip over the composer with a full room. Before the fix each was one sideways row (9 of 16 and 4 of 15 past the edge), which a
mouse wheel cannot move. Real app + real scripts in headless Chromium, routes stubbed; no model. Roles only. Auto-marked ``browser``."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

# 150% browser zoom on a 1920x1080 screen = a 1280x720 CSS viewport at device scale factor 1.5
CASES = [(1920, 1080, 1), (1280, 720, 1.5)]
_HOUSE = [{"id": "npc:%d" % i, "name": "Houseguest Number %d" % i, "status": "active"} for i in range(1, 16)]
_ME = {"id": "player", "name": "The Player", "status": "active"}


@pytest.fixture(scope="module")
def fe():
    import responsive_matrix as rm
    proc = rm.boot_fe()
    yield rm.FE
    rm.stop_fe(proc)


def _stub(page, path, body):
    page.route("**" + path, lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(body)))


_OUTSIDE = """([box, items]) => { const b = document.querySelector(box).getBoundingClientRect();
  return [...document.querySelectorAll(items)].filter(e => { const r = e.getBoundingClientRect();
    return r.left < b.left - 1 || r.right > b.right + 1 || r.top < b.top - 1 || r.bottom > b.bottom + 1; }).length; }"""


# ORW-1722: a face (with its name) counts as shown only when it is whole inside EVERY box that clips it: each ancestor that scrolls or hides its overflow,
# and the screen. Comparing a face with its own row missed the TV case where the row sat below the bottom of the notice zone's scroll area.
_CUT = """(items) => { const W = window.innerWidth, H = window.innerHeight, cut = [];
  for (const e of document.querySelectorAll(items)) { const r = e.getBoundingClientRect();
    const boxes = [['screen', 0, 0, W, H]];
    for (let a = e.parentElement; a && a !== document.documentElement; a = a.parentElement) {
      const cs = getComputedStyle(a); if (cs.overflowX === 'visible' && cs.overflowY === 'visible') continue;
      const b = a.getBoundingClientRect(); const L = b.left + a.clientLeft, T = b.top + a.clientTop;
      boxes.push([a.id || a.className, L, T, L + a.clientWidth, T + a.clientHeight]); }
    const by = boxes.find(([, L, T, R, B]) => r.left < L - 1 || r.top < T - 1 || r.right > R + 1 || r.bottom > B + 1);
    if (by) cut.push((e.textContent || '').trim().slice(0, 12) + ' cut by ' + by[0]); }
  return cut; }"""


# the premiere welcome card is up in both cases (it stays until the player closes it); they differ in who is still to meet
@pytest.mark.parametrize("one_met", [False, True], ids=["everyone-met", "one-met"])
# ORW-1722: and at 175% (1920x1080 / 1.75 = 1097x617 css px), a page wider than the phone breakpoint but well under 700px tall
@pytest.mark.parametrize("vw,vh,dsf", CASES + [(1097, 617, 1.75)])
def test_both_cast_strips_show_every_face(fe, vw, vh, dsf, one_met):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=dsf).new_page()
            met = ["npc:1"] if one_met else [h["id"] for h in _HOUSE]
            _stub(page, "/api/orwell/state", {"started": True, "phase": "premiere", "moment": "premiere", "week": 1, "asleep": [], "player": _ME,
                                              "house": _HOUSE, "premiere": {"met": met, "remaining": [h["id"] for h in _HOUSE if h["id"] not in met]}})
            _stub(page, "/api/orwell/status", {"started": True, "phase": "premiere", "week": 1, "nominees": []})
            _stub(page, "/api/orwell/whereabouts", {"whereabouts": {"room": "living-room", "present": _HOUSE}})
            _stub(page, "/api/orwell/roster", {"roster": [_ME] + _HOUSE})
            page.goto(fe, wait_until="domcontentloaded")
            ready = ("document.querySelectorAll('#os-prem-strip .os-tile').length === 16"
                     " && document.querySelectorAll('#orwell-room-strip .ors-chip').length === 15"
                     " && !!document.getElementById('orwell-premiere-tutorial')")
            for _ in range(200):  # evaluate, not wait_for_function: the app's CSP refuses the latter's string eval
                if page.evaluate(ready):
                    break
                page.wait_for_timeout(150)
            else:
                raise AssertionError("the two strips never filled")
            page.add_style_tag(content="*{animation:none!important;transition:none!important}")
            page.wait_for_timeout(300)
            for box, items in (("#os-prem-strip", "#os-prem-strip .os-tile"), ("#orwell-room-strip .ors-row", "#orwell-room-strip .ors-chip")):
                assert page.evaluate(_OUTSIDE, [box, items]) == 0, f"{vw}x{vh}@{dsf}: faces past the edge of {box}"
            if page.evaluate("document.getElementById('gadget-rail').getBoundingClientRect().left >= innerWidth"):
                page.evaluate("document.getElementById('gadget-rail-open').click()")   # a narrower page keeps the side panel in a drawer: open it
                page.wait_for_timeout(400)
            for items in ("#os-prem-strip .os-tile", "#orwell-room-strip .ors-chip"):   # a whole chip: the face and the name under it
                cut = page.evaluate(_CUT, items)
                assert not cut, f"{vw}x{vh}@{dsf} one_met={one_met}, welcome card open: faces cut by a scroll area or the screen: {cut}"
            # the strips sit inside their panels, and the panel adds no sideways scroll
            assert page.evaluate(_OUTSIDE, ["#gadget-rail", "#os-prem-strip .os-tile"]) == 0
            assert page.evaluate("(() => { const b = document.getElementById('gadget-rail-body'); return b.scrollWidth - b.clientWidth; })()") <= 0
        finally:
            browser.close()


@pytest.mark.parametrize("vw,vh,dsf", CASES)
def test_the_welcome_card_shows_whole(fe, vw, vh, dsf):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=dsf).new_page()
            _stub(page, "/api/orwell/state", {"started": True, "phase": "premiere", "moment": "premiere", "week": 1, "asleep": [], "player": _ME,
                                              "house": _HOUSE, "premiere": {"met": ["npc:1"], "remaining": [h["id"] for h in _HOUSE[1:]]}})
            _stub(page, "/api/orwell/status", {"started": True, "phase": "premiere", "week": 1, "nominees": []})
            _stub(page, "/api/orwell/whereabouts", {"whereabouts": {"room": "living-room", "present": _HOUSE}})
            _stub(page, "/api/orwell/roster", {"roster": [_ME] + _HOUSE})
            page.goto(fe, wait_until="domcontentloaded")
            for _ in range(200):
                if page.evaluate("!!document.getElementById('orwell-premiere-tutorial')"
                                 " && document.querySelectorAll('#orwell-room-strip .ors-chip').length === 15"):
                    break
                page.wait_for_timeout(150)
            else:
                raise AssertionError("the welcome card and the room strip never showed")
            page.add_style_tag(content="*{animation:none!important;transition:none!important}")
            page.wait_for_timeout(300)
            assert page.evaluate(_OUTSIDE, ["#orwell-notice-zone", "#orwell-premiere-tutorial"]) == 0, f"{vw}x{vh}@{dsf}: the welcome card is cut off"
        finally:
            browser.close()


@pytest.mark.parametrize("vw,vh,dsf", CASES)
def test_a_docked_window_title_stays_clear_of_its_buttons(fe, vw, vh, dsf):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=dsf).new_page()
            _stub(page, "/api/orwell/state*", {"started": True, "phase": "finale", "week": 14, "player": _ME, "house": _HOUSE})
            _stub(page, "/api/orwell/recap*", {"recap": {"finished": True, "winner": {"name": "W"}, "weeksPlayed": 14, "placement": "jury", "highlights": ["Week 1: a vote"]}})
            page.goto(fe, wait_until="domcontentloaded")
            for _ in range(200):
                if page.evaluate("typeof window._orwellRetroEnsure === 'function'"):
                    break
                page.wait_for_timeout(150)
            page.evaluate("sessionStorage.removeItem('orwell-retro-dismissed'); window._orwellRetroEnsure()")
            for _ in range(100):
                if page.evaluate("!!document.querySelector('#orwell-retro.ow-docked .ow-title')"):
                    break
                page.wait_for_timeout(150)
            else:
                raise AssertionError("the retrospective never docked")
            page.add_style_tag(content="*{animation:none!important;transition:none!important}")
            page.wait_for_timeout(300)
            assert page.evaluate("""(() => { const t = document.querySelector('#orwell-retro .ow-title').getBoundingClientRect();
              return [...document.querySelectorAll('#orwell-retro .ow-controls button')].filter(b => { const r = b.getBoundingClientRect();
                return r.width && r.right > t.left + 0.5 && r.left < t.right - 0.5; }).length; })()""") == 0
        finally:
            browser.close()
