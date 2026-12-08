"""ORW-1413: with the phone turned sideways, kit windows and sheets stay inside the safe area (the sensor housing and the home indicator).
env() is 0 in a desktop browser, so the insets are emulated through the --safe-* tokens the kit reads. Auto-marked ``browser``. The sync_playwright browser comes from the fit guard; naming it here puts this file in the browser lane."""
import pytest

from _no_engine_page import ready
from test_orw1415_fit_guard_browser import LANDSCAPE_INSETS, _browser, _context, emulate_insets  # noqa: F401 (the fixture)

TOP, RIGHT, BOTTOM, LEFT = LANDSCAPE_INSETS

_OPEN = """([id, slot, extra]) => { const w = window.OrwellWindowKit.create(Object.assign({ id, title: 'A window', slot, slotKey: id }, extra));
  window.__w = w; w.open(); w.body.textContent = 'A line of text. '.repeat(400); }"""
_RECT = "(id) => { const r = document.getElementById(id).getBoundingClientRect(); return { l: r.left, r: r.right, t: r.top, b: r.bottom, vw: innerWidth, vh: innerHeight }; }"


def _inside(page, ident):
    page.wait_for_timeout(500)
    r = page.evaluate(_RECT, ident)
    assert r["l"] >= LEFT - 0.5 and r["r"] <= r["vw"] - RIGHT + 0.5, r
    assert r["t"] >= TOP - 0.5 and r["b"] <= r["vh"] - BOTTOM + 0.5, r
    return r


@pytest.fixture
def page(_browser):  # noqa: F811
    browser, base = _browser
    ctx = _context(browser, "landscape")
    page = ctx.new_page()
    page.goto(base + "/", wait_until="domcontentloaded")
    page.wait_for_function("() => window.OrwellWindowKit && window.OrwellSheetKit && window.OrwellSlots", timeout=30000)
    assert ready(page)
    emulate_insets(page)
    yield page
    ctx.close()


@pytest.mark.parametrize("slot", ["top-left", "top-right", "top-center", "bottom-right"])
def test_a_window_opens_inside_the_insets(page, slot):
    page.evaluate(_OPEN, ["orw1413", slot, {}])
    _inside(page, "orw1413")


@pytest.mark.parametrize("slot,key", [("top-left", "ArrowLeft"), ("top-right", "ArrowRight")])
def test_a_moved_window_stops_at_the_inset(page, slot, key):
    page.evaluate(_OPEN, ["orw1413", slot, {}])
    page.wait_for_timeout(500)
    page.focus("#orw1413 .ow-titlebar")
    for _ in range(60):
        page.keyboard.press(key)
    _inside(page, "orw1413")


@pytest.mark.parametrize("edge", ["left", "right"])
def test_a_dragged_window_comes_back_inside(page, edge):
    page.evaluate(_OPEN, ["orw1413", "top-center", {}])
    page.wait_for_timeout(500)
    box = page.locator("#orw1413 .ow-titlebar").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(2 if edge == "left" else 842, 200, steps=8)
    page.mouse.up()
    _inside(page, "orw1413")


def test_rotating_keeps_sheet_and_window_inside(page):
    page.set_viewport_size({"width": 390, "height": 844})
    page.evaluate(_OPEN, ["orw1413", "top-left", {}])
    page.set_viewport_size({"width": 844, "height": 390})
    _inside(page, "orw1413")


def test_a_narrow_landscape_sheet_sits_between_the_insets(page):
    page.set_viewport_size({"width": 667, "height": 375})
    page.evaluate(_OPEN, ["orw1413", "top-left", {}])
    page.wait_for_timeout(500)
    r = page.evaluate(_RECT, "orw1413")
    assert r["l"] >= LEFT - 0.5 and r["r"] <= r["vw"] - RIGHT + 0.5, r


def test_the_action_sheet_sits_between_the_insets(page):
    page.set_viewport_size({"width": 780, "height": 360})
    page.evaluate("() => { const s = window.OrwellSheetKit.create({ id: 'orw1413-sheet', title: 'Choose' }); s.open(); }")
    page.wait_for_timeout(500)
    r = page.evaluate(_RECT, "orw1413-sheet")
    assert r["l"] >= LEFT - 0.5 and r["r"] <= r["vw"] - RIGHT + 0.5, r
