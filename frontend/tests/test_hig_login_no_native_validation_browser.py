"""HIG audit 2026-12-02 (class: native validation bubbles) - the sign-in page answers an empty field in its own voice.

ORW-993 removed the browser's native "Please fill out this field" bubble from the composer. The same class was still on the
sign-in page every player passes: login.html's #authForm had no `novalidate` and its username/password fields carry
`required`, so pressing Sign In with an empty field popped the native bubble (Chrome, Safari) instead of the page's own error
line (#error, role=alert). Now the form is novalidate; the submit handler names the empty field in #error, marks it
aria-invalid, focuses it and sends nothing; typing clears the mark.

Asserted at 1280x720 and an iPhone 390x844: an empty Sign In fires no `invalid` event, makes no /api/auth/login request,
shows "Enter your username." and focuses the username field; with the username filled it asks for the password; with both
filled the request goes out. Fails on main (the form is not novalidate, so the click fires `invalid` and shows no #error).
"""
import json

import pytest

from test_orw1204_waits_browser import _boot_app, _stop

CASES = [(1280, 720, False), (390, 844, True)]


@pytest.fixture(scope="module")
def auth_base():
    proc, url = _boot_app(True)
    yield url
    _stop(proc)


_STATE = r"""
() => {
  const e = document.getElementById('error');
  const a = document.activeElement;
  return { invalid: window.__invalid || 0, novalidate: document.getElementById('authForm').noValidate,
           error: e && getComputedStyle(e).display !== 'none' ? e.textContent.trim() : '',
           focus: a ? a.id : null,
           userInvalid: document.getElementById('username').getAttribute('aria-invalid'),
           passInvalid: document.getElementById('password').getAttribute('aria-invalid') };
}
"""


@pytest.mark.parametrize("vw,vh,touch", CASES)
def test_empty_sign_in_shows_the_pages_own_error_not_the_native_bubble(auth_base, vw, vh, touch):
    from playwright.sync_api import sync_playwright

    posts = []

    def login(route):
        posts.append(route.request.post_data)
        route.fulfill(status=401, content_type="application/json", body=json.dumps({"detail": "Invalid credentials"}))

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": vw, "height": vh}, has_touch=touch, is_mobile=touch)
        page = ctx.new_page()
        page.route("**/api/auth/status", lambda r: r.fulfill(status=200, content_type="application/json",
                                                             body=json.dumps({"configured": True, "signup_enabled": False, "auth_enabled": True})))
        page.route("**/api/auth/login", login)
        page.goto(auth_base + "/login", wait_until="domcontentloaded")
        page.wait_for_selector("#submitBtn", timeout=15000)
        # the submit handler is attached after the page's own awaits; the login status controller is created just before it
        page.wait_for_function("() => !!(window.OrwellProgress && window.OrwellProgress.get('login'))", timeout=15000)
        page.evaluate("() => { window.__invalid = 0; document.addEventListener('invalid', () => { window.__invalid++; }, true); }")

        page.click("#submitBtn")
        page.wait_for_timeout(300)
        s = page.evaluate(_STATE)
        assert s["novalidate"], f"{vw}x{vh}: #authForm must carry novalidate {s}"
        assert s["invalid"] == 0, f"{vw}x{vh}: an empty Sign In fired a native invalid event (the bubble) {s}"
        assert s["error"] == "Enter your username.", f"{vw}x{vh}: the page must name the empty field in #error {s}"
        assert s["focus"] == "username" and s["userInvalid"] == "true", f"{vw}x{vh}: focus and aria-invalid on the empty field {s}"
        assert not posts, f"{vw}x{vh}: an empty Sign In must not send a request {posts}"

        page.fill("#username", "someone")
        page.click("#submitBtn")
        page.wait_for_timeout(300)
        s = page.evaluate(_STATE)
        assert s["invalid"] == 0 and s["error"] == "Enter your password.", f"{vw}x{vh}: {s}"
        assert s["focus"] == "password" and s["passInvalid"] == "true" and s["userInvalid"] is None, f"{vw}x{vh}: {s}"
        assert not posts, f"{vw}x{vh}: {posts}"

        page.fill("#password", "a-password-1")
        page.click("#submitBtn")
        for _ in range(50):
            if posts:
                break
            page.wait_for_timeout(100)
        assert len(posts) == 1, f"{vw}x{vh}: a filled form must still sign in {posts}"
        assert page.evaluate("() => document.getElementById('password').getAttribute('aria-invalid')") is None
        browser.close()
