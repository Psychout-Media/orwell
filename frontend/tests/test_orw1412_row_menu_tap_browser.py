"""ORW-1412 follow-up: on an iPad the chat row's menu button answers to a finger over 44x44 (it was drawn about 28x20; a phone hides it and uses a long press). Auto-marked ``browser``. The sync_playwright browser comes from the fit guard; naming it here puts this file in the browser lane."""
from _no_engine_page import ready
from test_orw1415_fit_guard_browser import _browser, _context  # noqa: F401 (the fixture)

_ROW = """() => { const row = (n) => '<div class="list-item session-item"><span class="grow text-ellipsis">A chat</span><button class="hamburger session-menu-btn" id="orw-menu-' + n + '">v</button></div>';
  const host = document.createElement('div'); host.id = 'orw-rows'; host.style.cssText = 'position:fixed;top:80px;left:80px;width:240px;z-index:2147483647;background:#000';
  host.innerHTML = row(1) + row(2); document.body.appendChild(host); }"""


def test_the_row_menu_button_is_44_by_44_on_an_ipad(_browser):  # noqa: F811
    browser, base = _browser
    ctx = _context(browser, "tablet")
    try:
        page = ctx.new_page()
        page.goto(base + "/", wait_until="domcontentloaded")
        page.wait_for_function("() => window.OrwellWindowKit", timeout=30000)
        assert ready(page)
        page.evaluate(_ROW)
        page.wait_for_timeout(300)
        a, b = (page.locator("#orw-menu-%d" % n).bounding_box() for n in (1, 2))
        assert a["width"] >= 44 and a["height"] >= 44, a
        assert a["y"] + a["height"] <= b["y"] + 0.5, "the two rows' buttons must not overlap: %s %s" % (a, b)
    finally:
        ctx.close()
