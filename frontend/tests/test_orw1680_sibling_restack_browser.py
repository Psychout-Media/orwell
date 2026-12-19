"""ORW-1680: a window the player dragged stays where they dropped it when ANOTHER window in its slot shows, hides or
changes height (browser gate).

The smoke's "kit: trusted drag" check went red with dx right and dy ~8 instead of ~90. Root cause, proved with an
instrumented smoke run: the finale window (slot top-left, opened and dragged by the F2 check just before) still sat in
the same slot ABOVE the smoke window, 71 px tall. orwellSlots.restackSlot measured a dragged window's saved offset from
the slot's running stack cursor, so the offset carried the finale's height + GAP (81 px). Then the smoke un-routes the
finale's reads, and the finale's next poll (its own timer, landing at a random moment on a slow runner) finds no game and
hides the panel; the re-stack that follows moved the dropped smoke window UP by those 81 px (90 - 81 = dy 8). Any
dragged window moved the same way whenever a sibling above it in its slot came, went or grew.

The fix anchors a dragged window to its slot's own anchor (no siblings above, no banner), so only the drag and the
drag-end save place it. Old code fails every case below by the sibling's height + GAP. Auto-marked ``browser`` by
conftest (sync_playwright). Game build, no engine (the engine-down holding card is dismissed first).
"""
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

import pytest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

from _ports import free_port as _free_port  # ORW-414: one shared free-port helper

TOL = 3  # px: a trusted pointer drag lands within a pixel or two; a sibling jump is 50+ px


def _boot(env, port):
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=FRONTEND, env=env,
        stdout=open(f"/tmp/fe-orw1680-sib-{port}.log", "w"), stderr=subprocess.STDOUT,
    )
    base = f"http://127.0.0.1:{port}"
    for _ in range(600):
        if proc.poll() is not None:
            raise RuntimeError(f"uvicorn exited early; see /tmp/fe-orw1680-sib-{port}.log")
        try:
            urllib.request.urlopen(base + "/openapi.json", timeout=2)
            return proc, base
        except Exception:
            time.sleep(0.2)
    proc.terminate()
    raise RuntimeError("server never became ready")


@pytest.fixture(scope="module")
def _app():
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except Exception:
        pytest.skip("playwright not installed")
    env = dict(
        os.environ,
        ORWELL_GAME_BUILD="1",
        AUTH_ENABLED="false",
        LOCALHOST_BYPASS="true",
        ORWELL_ENRICHMENT_POLICY="soft",
        PLAYWRIGHT_BROWSERS_PATH=os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/opt/pw-browsers"),
        DATABASE_URL="sqlite:///" + os.path.join(tempfile.mkdtemp(prefix="orwell-1680-"), "app.db"),
    )
    port = _free_port()
    try:
        proc, base = _boot(env, port)
    except RuntimeError as e:
        pytest.skip(str(e))
    yield base
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()


# Same frosted-off theme seed the browser smoke uses (stable window mechanics under headless rendering).
_SEED = ("try { localStorage.setItem('orwell-theme', JSON.stringify({ name: 'dark', frosted: false, colors: "
         "{ bg:'#282c34', fg:'#9cdef2', panel:'#111111', border:'#355a66', red:'#e06c75' } })); } catch (e) {}")

# Two windows in ONE slot: the sibling first (it stacks above), then the window the test drags.
_OPEN = r"""(slot) => {
  Object.keys(localStorage).filter(k => /orwell-slot-offset:(v2:)?orw1680|winsize-ow-1680/.test(k)).forEach(k => localStorage.removeItem(k));
  const mk = (id, key, html) => { const w = window.OrwellWindowKit.create({ id, title: id, slot, slotKey: key, content: html, icon: '' });
                                  w.open(document.body); return w; };
  window._sib = mk('ow-1680-sib', 'orw1680sib', '<div style="width:260px;height:40px">sibling</div>');
  window._drag = mk('ow-1680-drag', 'orw1680drag', '<div style="width:300px;height:120px">dragged</div>');
}"""

_RECT = "() => { const r = document.getElementById('ow-1680-drag').getBoundingClientRect(); return [r.left, r.top]; }"
# The open animation scales the window in, and getBoundingClientRect reads the scaled box: on a slow runner a fixed
# 60 ms is not "settled" (a main run measured the start 3 px short mid-animation). Wait by condition: no running
# animation on either window and the box identical across two frames.
_SETTLED = r"""() => new Promise(res => {
  const ids = ['ow-1680-drag', 'ow-1680-sib'];
  const box = () => ids.map(i => { const e = document.getElementById(i); if (!e) return 'x'; const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].join(','); }).join('|');
  const running = () => document.getAnimations().some(a => a.playState === 'running' && ids.some(i => { const e = document.getElementById(i); return e && e.contains(a.effect && a.effect.target); }));
  let last = null, same = 0;
  const tick = () => { const b = box(); same = (b === last && !running()) ? same + 1 : 0; last = b; same >= 3 ? res(b) : requestAnimationFrame(tick); };
  requestAnimationFrame(tick);
})"""
_FRAMES = "() => new Promise(res => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(res, 60))))"


def _page(browser, base):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.add_init_script(_SEED)
    page.goto(base + "/", wait_until="load", timeout=30000)
    page.wait_for_selector("textarea", state="attached", timeout=30000)
    try:  # engine down: the dark-house holding card mounts as a modal; dismiss it like a person would
        page.wait_for_selector("#orwell-onboarding", timeout=8000)
        page.keyboard.press("Escape")
        page.wait_for_function("() => !document.getElementById('orwell-onboarding')", timeout=5000)
    except Exception:
        pass
    page.wait_for_function("() => !!(window.OrwellWindowKit && window.OrwellSlots)", timeout=15000)
    return page


def _drag(page, dx=120, dy=90):
    """A trusted titlebar drag; returns the window's (left, top) right after the drop."""
    page.evaluate(_SETTLED)
    kb = page.query_selector("#ow-1680-drag .ow-titlebar").bounding_box()
    x0, y0 = kb["x"] + 30, kb["y"] + kb["height"] / 2
    assert page.evaluate("([x, y]) => !!document.elementFromPoint(x, y).closest('#ow-1680-drag')", [x0, y0])
    start = page.evaluate(_RECT)
    page.mouse.move(x0, y0)
    page.mouse.down()
    for i in range(1, 7):
        page.mouse.move(x0 + dx * i / 6, y0 + dy * i / 6)
    page.mouse.up()
    dropped = page.evaluate(_RECT)
    assert abs(dropped[0] - start[0] - dx) <= TOL and abs(dropped[1] - start[1] - dy) <= TOL, (start, dropped)
    return dropped


def _assert_stays(page, dropped, what):
    page.evaluate(_SETTLED)
    now = page.evaluate(_RECT)
    assert abs(now[0] - dropped[0]) <= TOL and abs(now[1] - dropped[1]) <= TOL, (
        f"the dropped window moved when {what}: dropped at {dropped}, now at {now}")


@pytest.mark.parametrize("slot", ["top-left", "top-right", "bottom-right"])
def test_a_dropped_window_stays_put_when_a_sibling_in_its_slot_hides_shows_or_grows(_app, slot):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = _page(browser, _app)
            page.evaluate(_OPEN, slot)
            # Drag toward the middle of the screen, so no viewport clamp gets a say in where it lands.
            dropped = _drag(page, -120 if slot.endswith("right") else 120, -90 if slot.startswith("bottom") else 90)
            # The finale's own poll hides its panel exactly like this (orwellFinale.js hidePanel), in the same task as the drop.
            page.evaluate("() => { document.getElementById('ow-1680-sib').style.display = 'none'; }")
            _assert_stays(page, dropped, "a sibling above it hid")
            page.evaluate("() => { document.getElementById('ow-1680-sib').style.display = 'block'; }")
            _assert_stays(page, dropped, "a sibling above it showed again")
            page.evaluate("() => { document.querySelector('#ow-1680-sib .ow-body div').style.height = '160px'; }")
            _assert_stays(page, dropped, "a sibling above it grew")
            page.evaluate("() => window._sib.close()")
            _assert_stays(page, dropped, "a sibling above it closed")
        finally:
            browser.close()


def test_the_dropped_place_survives_a_reload_with_a_different_sibling_set(_app):
    """The saved offset is measured from the slot's own anchor, so a reload where the sibling is not open
    puts the window back exactly where the player dropped it."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = _page(browser, _app)
            page.evaluate(_OPEN, "top-left")
            dropped = _drag(page)
            page.reload(wait_until="load")
            page.wait_for_selector("textarea", state="attached", timeout=30000)
            try:
                page.wait_for_selector("#orwell-onboarding", timeout=8000)
                page.keyboard.press("Escape")
            except Exception:
                pass
            page.wait_for_function("() => !!(window.OrwellWindowKit && window.OrwellSlots)", timeout=15000)
            page.evaluate("""() => { window.OrwellWindowKit.create({ id: 'ow-1680-drag', title: 'x', slot: 'top-left', slotKey: 'orw1680drag',
                                     content: '<div style="width:300px;height:120px">dragged</div>', icon: '' }).open(document.body); }""")
            page.wait_for_timeout(400)  # the open animation scales the window in; read it settled
            _assert_stays(page, dropped, "the page reloaded without the sibling")
        finally:
            browser.close()


def test_an_offset_saved_before_the_fix_is_dropped_not_misread(_app):
    """ORW-1712: an offset saved by the pre-ORW-1680 code (under the unversioned key) was measured from the window's stacked place, below its
    siblings. Read with the new meaning (from the slot's own anchor) it moved the window up by the siblings' height + GAP on the first load after
    the update. The key is versioned now: the old offset is dropped (and removed), so the window stacks in its slot as an undragged window."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = _page(browser, _app)
            page.evaluate(_OPEN, "top-left")
            page.evaluate(_SETTLED)
            stacked = page.evaluate(_RECT)
            # the pre-fix code saved {dx, dy} under the unversioned key for a drop 120 right and 90 down of the stacked place
            legacy = page.evaluate("""() => { const k = window.orwellUserKey('orwell-slot-offset:orw1680drag');
                                         localStorage.setItem(k, JSON.stringify({ dx: 120, dy: 90 })); window.OrwellSlots.restackAll(); return k; }""")
            assert legacy, "the page has a storage namespace"
            page.evaluate(_SETTLED)
            now = page.evaluate(_RECT)
            assert abs(now[0] - stacked[0]) <= TOL and abs(now[1] - stacked[1]) <= TOL, (
                f"a pre-fix offset was read with the new meaning: stacked at {stacked}, now at {now}")
            assert page.evaluate("(k) => localStorage.getItem(k)", legacy) is None, "the pre-fix offset is removed"
            # a drag after the update is saved under the versioned key and still holds
            dropped = _drag(page)
            assert page.evaluate("() => !!localStorage.getItem(window.orwellUserKey('orwell-slot-offset:v2:orw1680drag'))")
            page.evaluate("() => window.OrwellSlots.restackAll()")
            _assert_stays(page, dropped, "the slot re-stacked after a drag saved under the versioned key")
        finally:
            browser.close()
