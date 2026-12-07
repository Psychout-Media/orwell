"""ORW-1412: on an iPad (820x1180, touch) a chat row's menu is drawn and takes a tap; with a keyboard on a
mouse screen, tabbing to it draws it. On main it had zero width on both."""
import pytest

from test_orw1405_touch_targets_browser import _app, _browser  # noqa: F401  (shared real-app fixtures)
from _no_engine_page import ready

pytestmark = pytest.mark.browser  # the browser comes from the shared fixtures, so conftest cannot see it

SIZE = {"width": 820, "height": 1180}
BTN = "#session-list .list-item .session-menu-btn"
SHOWN = """(sel) => { const b = document.querySelector(sel), s = getComputedStyle(b);
  return { opacity: +s.opacity, width: b.getBoundingClientRect().width }; }"""


def _rows(browser, base, **kw):
    ctx = browser.new_context(viewport=SIZE, **kw)
    page = ctx.new_page()
    page.goto(base, wait_until="domcontentloaded")
    ready(page)
    made = page.request.post(base + "/api/session", form={
        "name": "orw1412", "endpoint_url": "http://127.0.0.1:9/v1", "model": "m", "skip_validation": "true"})
    assert made.ok, made.text()
    page.reload(wait_until="domcontentloaded")
    ready(page)
    page.wait_for_selector(BTN, state="attached")
    page.wait_for_timeout(1500)  # the saved sidebar state arrives after boot (layout sync)
    page.evaluate("""() => {  // test-only: the sidebar and its Chats section open, whatever the last run saved
      document.getElementById('sidebar').classList.remove('hidden');
      document.getElementById('sessions-section').classList.remove('collapsed');
      document.body.classList.remove('sidebar-collapsed');
    }""")
    page.locator(BTN).first.wait_for(state="attached")
    page.wait_for_function("(sel) => document.querySelector(sel).parentElement.getBoundingClientRect().height > 0", arg=BTN)
    page.wait_for_timeout(500)
    return ctx, page


def test_a_chat_row_menu_is_drawn_and_tappable_on_an_ipad(_app, _browser):  # noqa: F811
    ctx, page = _rows(_browser, _app, has_touch=True, is_mobile=True)
    try:
        got = page.evaluate(SHOWN, BTN)
        assert got["opacity"] >= 0.5 and got["width"] >= 28, got
        box = page.locator(BTN).first.bounding_box()
        page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.get_by_role("menuitem", name="Rename").wait_for(timeout=4000)
    finally:
        ctx.close()


def test_keyboard_focus_draws_the_hidden_menu_button(_app, _browser):  # noqa: F811
    ctx, page = _rows(_browser, _app)
    try:
        page.mouse.move(800, 1100)
        assert page.evaluate(SHOWN, BTN)["width"] == 0  # a mouse screen still hides it at rest
        page.locator(BTN).first.focus()
        page.wait_for_function(  # the reveal is a transition
            f"(sel) => {{ const g = ({SHOWN})(sel); return g.opacity === 1 && g.width >= 24; }}", arg=BTN, timeout=5000)
    finally:
        ctx.close()
