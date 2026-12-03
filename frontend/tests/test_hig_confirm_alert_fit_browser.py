"""HIG audit 2026-12-02 (class: legacy CSS keyed to an id the kit now owns) - the confirm and prompt dialogs are alerts.

Seen in a real browser on main: styledConfirm / styledPrompt (ui.js) compose the OrwellWindow kit's modal tier and keep the
ids `styled-confirm-overlay` / `styled-prompt-overlay`. style.css still carried the pre-#660 full-screen overlay rules for those
ids (`position:fixed; top:0; left:0; width:100%; height:100%; z-index:99999`, every one `!important`), so the kit window itself
became a 64vw x (100vh - 8px) panel pinned to the top-left corner, over the sidebar: 819x712 at 1280x720, full screen on a
phone. Every game confirm rides this dialog ("End this season and start a new one?", "Recast from scratch?", "See how it
ends?"). Also: a destructive confirm put focus on the destructive button, so a stray Enter ended the season; Apple's HIG
(Alerts) makes Cancel the default when the action is destructive, which is what ui.js's own comment promised.

Asserted per size (1280x720 and 1920x1080, TV sizes; an iPhone 390x844 at 3x and an iPhone SE 375x667): the dialog is inside the viewport; on a
desktop it is alert-sized (at most 560 px wide and half the viewport tall), horizontally centred and clear of the sidebar; its
z-index is the kit's modal tier (below the 11000 system banner), not the old 99999; a destructive confirm focuses Cancel, a
safe confirm focuses its action, the prompt focuses its field, and on a phone the prompt's field sits in the upper part of
the screen, clear of the on-screen keyboard. Fails on main (the rect and the focus asserts).
"""
import json

import pytest

from test_orw993_window_fit_browser import _app  # noqa: F401  (the shared FE fixture: game build, no auth, temp sqlite)

# 1920x1080 is a 4K TV at 200% (and a 1080p TV at 100%), 1280x720 a 1080p TV at 150%; the phones are an iPhone 14 and an SE.
CASES = [(1280, 720, 1, False), (1920, 1080, 1, False), (390, 844, 3, True), (375, 667, 2, True)]

_RECT = r"""
(id) => {
  const e = document.getElementById(id);
  if (!e) return { error: 'no #' + id };
  const r = e.getBoundingClientRect();
  const sb = document.getElementById('sidebar');
  const s = sb ? sb.getBoundingClientRect() : null;
  const overSidebar = !!(s && s.width > 0 && s.height > 0 && r.left < s.right && r.right > s.left && r.top < s.bottom && r.bottom > s.top);
  const a = document.activeElement;
  return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height,
           vw: window.innerWidth, vh: window.innerHeight, z: parseInt(getComputedStyle(e).zIndex, 10) || 0,
           overSidebar, focus: a ? a.id : null };
}
"""


def _open(page, js, wid):
    page.evaluate(js)
    page.wait_for_selector("#" + wid, state="visible", timeout=30000)
    page.wait_for_timeout(400)  # the kit's open animation (.18s) + the slot placement
    return page.evaluate(_RECT, wid)


def _check_fit(res, label, touch):
    assert res.get("error") is None, (label, res)
    tol = 1
    assert res["left"] >= -tol and res["top"] >= -tol, f"{label}: starts off-screen {res}"
    assert res["right"] <= res["vw"] + tol and res["bottom"] <= res["vh"] + tol, f"{label}: outside the viewport {res}"
    assert res["z"] < 11000, f"{label}: z-index {res['z']} climbs over the system banner (the old 99999 !important) {res}"
    if not touch:
        assert res["width"] <= 560, f"{label}: {res['width']:.0f}px wide - a panel, not an alert {res}"
        assert res["height"] <= res["vh"] / 2, f"{label}: {res['height']:.0f}px tall - a panel, not an alert {res}"
        centre = res["left"] + res["width"] / 2
        assert abs(centre - res["vw"] / 2) <= 2, f"{label}: not horizontally centred {res}"
        assert not res["overSidebar"], f"{label}: covers the sidebar {res}"


@pytest.mark.parametrize("vw,vh,dsf,touch", CASES)
def test_confirm_and_prompt_are_alert_sized_and_destructive_defaults_to_cancel(_app, vw, vh, dsf, touch):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=dsf, has_touch=touch, is_mobile=touch)
        page = None

        def fresh():
            # one fresh page per dialog: closing a dialog is not what this gate measures (and a 4K software-rendered frame
            # can take seconds). The engine probe answers healthy, so the offline "house is dark" modal never opens on top.
            nonlocal page
            if page is not None:
                page.close()
            page = ctx.new_page()
            ok = lambda body: (lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(body)))
            page.route("**/api/orwell/health", ok({"engine": True}))
            page.route("**/api/orwell/state", ok({"started": True, "asleep": []}))
            page.route("**/api/orwell/status", ok({}))
            page.goto(_app, wait_until="domcontentloaded")
            page.wait_for_function("() => window.OrwellWindowKit && window.styledConfirm && window.uiModule && window.uiModule.styledPrompt")
            page.wait_for_timeout(1500)  # let the boot settle (its own focus moves) before a dialog opens

        fresh()
        res = _open(page, """() => { window.styledConfirm('End this season and start a new one?\\n\\nYour season is still in progress.',
            { confirmText: 'End season, start new', cancelText: 'Stay in my season', danger: true }); }""", "styled-confirm-overlay")
        _check_fit(res, f"destructive confirm {vw}x{vh}", touch)
        assert res["focus"] == "styled-confirm-cancel", f"{vw}x{vh}: a destructive confirm must focus Cancel, focus is on {res['focus']!r}"

        fresh()
        res = _open(page, "() => { window.styledConfirm('Archive 3 sessions?', { confirmText: 'Archive' }); }", "styled-confirm-overlay")
        _check_fit(res, f"safe confirm {vw}x{vh}", touch)
        assert res["focus"] == "styled-confirm-ok", f"{vw}x{vh}: a safe confirm keeps its action as the default, focus is on {res['focus']!r}"

        fresh()
        res = _open(page, "() => { window.uiModule.styledPrompt('Name this folder:', { title: 'New folder' }); }", "styled-prompt-overlay")
        _check_fit(res, f"prompt {vw}x{vh}", touch)
        page.wait_for_timeout(200)  # the prompt focuses its field on the next frame
        assert page.evaluate("() => document.activeElement && document.activeElement.id") == "styled-prompt-input"
        if touch:
            # the on-screen keyboard covers roughly the lower 40% of a phone: the text field must sit above it
            bottom = page.evaluate("() => document.getElementById('styled-prompt-input').getBoundingClientRect().bottom")
            assert bottom <= vh * 0.55, f"{vw}x{vh}: the prompt's field ends at {bottom:.0f}px, under where the keyboard rises"
        browser.close()
