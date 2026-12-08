"""ORW-1406, real browser: the tablet tier. Below 1100px the House rail is a toggleable overlay, so the conversation keeps 560px or more.

The REAL game-build front end in Chromium with the API stubbed (no engine). A stand-in gadget in #gadget-rail-body makes the rail show (the rail is content-driven) and a nominations decision is
raised through the real orwellDecision.js. Asserted at the card's sizes: the conversation and composer width, the rail and the sidebar one tap away, the decision card unclipped, and a resize across
the tier with no horizontal scroll. Set ORW1406_SHOTS to a folder to keep screenshots. Roles only."""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

import pytest

from _ports import free_port

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MIN_CHAT = 560
SHOTS = os.environ.get("ORW1406_SHOTS")

PENDING = {"kind": "nominations", "binding": True, "pick": 2,
           "options": [{"id": f"npc:{i}", "name": f"Houseguest Number {w}"}
                       for i, w in enumerate(("One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight"), 1)]}


@pytest.fixture(scope="module")
def app_url():
    pytest.importorskip("playwright.sync_api")
    port = free_port()
    env = dict(os.environ, ORWELL_GAME_BUILD="1", AUTH_ENABLED="false", LOCALHOST_BYPASS="true",
               ORWELL_ENGINE_MCP_URL=f"http://127.0.0.1:{free_port()}",
               DATABASE_URL="sqlite:///" + os.path.join(tempfile.mkdtemp(prefix="orwell-1406-"), "app.db"))
    log = f"/tmp/fe-orw1406-{port}.log"
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port)],
                            cwd=FRONTEND, env=env, stdout=open(log, "w"), stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(600):
            if proc.poll() is not None:
                raise RuntimeError(f"uvicorn exited early; see {log}")
            try:
                urllib.request.urlopen(base + "/openapi.json", timeout=2)
                break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError("server never became ready")
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


@pytest.fixture(scope="module")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def _j(o):
    return {"status": 200, "content_type": "application/json", "body": json.dumps(o)}


_WHY_HIDDEN = """() => {
  const chain = [];
  for (let e = document.querySelector('#chat-history'); e; e = e.parentElement) {
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    chain.push([e.id || e.tagName, Math.round(r.width), Math.round(r.height), cs.display, cs.visibility, String(e.className)]);
  }
  const sheets = [...document.querySelectorAll('link[rel=stylesheet]')].map((l) => { try { return [l.getAttribute('href'), l.sheet ? l.sheet.cssRules.length : 'not loaded']; } catch (_) { return [l.getAttribute('href'), 'unreadable']; } });
  return JSON.stringify({ chain, sheets });
}"""


def _open(browser, url, width, height):
    from _no_engine_page import ready
    page = browser.new_context(viewport={"width": width, "height": height}, has_touch=True, reduced_motion="reduce").new_page()
    page.route("**/api/orwell/state", lambda r: r.fulfill(**_j({"started": True, "asleep": []})))
    page.route("**/api/orwell/status", lambda r: r.fulfill(**_j({"pending": PENDING})))
    page.route("**/api/orwell/roster", lambda r: r.fulfill(**_j({"roster": []})))
    page.route("**/api/orwell/whereabouts", lambda r: r.fulfill(**_j({"whereabouts": {"room": "kitchen", "present": []}})))
    page.goto(url, wait_until="domcontentloaded")
    try:
        page.wait_for_selector("#chat-history", timeout=15000)
    except Exception as exc:
        raise AssertionError(f"#chat-history never showed: {page.evaluate(_WHY_HIDDEN)}") from exc
    ready(page)
    page.evaluate("""() => {
      const g = document.createElement('div');
      g.id = 'orw1406-gadget'; g.className = 'og-card'; g.style.display = 'block';
      g.textContent = 'House status stand-in';
      document.getElementById('gadget-rail-body').appendChild(g);
    }""")
    page.wait_for_selector("#gadget-rail:not([hidden])", state="attached", timeout=10000)
    page.evaluate("(p) => window.dispatchEvent(new CustomEvent('orwell:pending', { detail: { pending: p } }))", PENDING)
    page.wait_for_selector(".odec .odec-opt", timeout=10000)
    _settle(page)
    return page


def _settle(page):
    page.wait_for_timeout(600)  # the 160ms chat-margin, 220ms rail and 250ms sidebar transitions


def _shot(page, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        page.screenshot(path=os.path.join(SHOTS, name + ".png"))


def _layout(page):
    return page.evaluate("""() => {
      const box = (s) => { const e = document.querySelector(s); if (!e) return null;
        const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
        return { w: r.width, left: r.left, right: r.right, shown: cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 0, position: cs.position }; };
      return { vw: innerWidth, scroll: document.documentElement.scrollWidth, composer: box('.chat-input-bar'), history: box('#chat-history'),
               rail: box('#gadget-rail'), opener: box('#gadget-rail-open'), sidebar: box('#sidebar'), burger: box('#hamburger-btn') };
    }""")


def _assert_conversation_width(m):
    assert m["composer"]["w"] >= MIN_CHAT, m
    assert m["history"]["w"] >= MIN_CHAT, m
    assert m["scroll"] <= m["vw"], m


@pytest.mark.parametrize("width,height", [(769, 1024), (820, 1180), (1024, 768), (1099, 800)])
def test_below_1100_the_rail_is_an_overlay_and_the_conversation_keeps_its_width(browser, app_url, width, height):
    page = _open(browser, app_url, width, height)
    try:
        _shot(page, f"{width}x{height}-closed")
        m = _layout(page)
        _assert_conversation_width(m)
        assert not m["rail"]["shown"], m
        assert m["opener"]["shown"] and m["opener"]["right"] <= width, m

        page.tap("#gadget-rail-open")
        _settle(page)
        _shot(page, f"{width}x{height}-open")
        o = _layout(page)
        assert o["rail"]["shown"] and o["rail"]["position"] == "fixed" and o["rail"]["right"] <= width + 1, o
        assert o["composer"]["w"] == m["composer"]["w"], "opening the overlay must not squeeze the conversation"
        assert page.locator("#gadget-rail-body").is_visible() and page.locator("#gadget-rail-close").is_visible()
        page.tap("#gadget-rail-close")
        _settle(page)
        assert not _layout(page)["rail"]["shown"]

        # the sidebar: pinned where it fits, otherwise one tap away
        if not (m["sidebar"]["shown"] and m["sidebar"]["w"] > 100):
            assert m["burger"]["shown"], m
            page.tap("#hamburger-btn")
            _settle(page)
            s = _layout(page)["sidebar"]
            assert s["shown"] and s["w"] > 100, s
    finally:
        page.context.close()


@pytest.mark.parametrize("width,height", [(769, 1024), (820, 1180), (1024, 768)])
def test_the_decision_card_is_not_clipped(browser, app_url, width, height):
    page = _open(browser, app_url, width, height)
    try:
        bad = page.evaluate("""() => {
          const card = document.querySelector('.odec'), c = card.getBoundingClientRect(), out = [];
          if (c.left < 0 || c.right > innerWidth) out.push('card outside the viewport');
          card.querySelectorAll('.odec-title, .odec-head > *, .odec-opt').forEach((e) => {
            const r = e.getBoundingClientRect();
            if (r.width && (r.left < c.left - 1 || r.right > c.right + 1 || e.scrollWidth > e.clientWidth + 1)) out.push(e.className + ': ' + e.textContent.trim());
          });
          return out;
        }""")
        assert not bad, bad
    finally:
        page.context.close()


def test_1180_keeps_the_pinned_rail(browser, app_url):
    page = _open(browser, app_url, 1180, 820)
    try:
        _shot(page, "1180x820")
        m = _layout(page)
        _assert_conversation_width(m)
        assert m["rail"]["shown"] and m["rail"]["position"] != "fixed", m
        assert not m["opener"]["shown"], m
        assert m["sidebar"]["shown"] and m["sidebar"]["w"] > 100, m
    finally:
        page.context.close()


def test_resizing_across_the_tier_changes_layout_with_no_horizontal_scroll(browser, app_url):
    page = _open(browser, app_url, 1180, 820)
    try:
        for width in (1024, 820, 790, 1024, 1180):
            page.set_viewport_size({"width": width, "height": 820})
            _settle(page)
            m = _layout(page)
            _assert_conversation_width(m)
            assert m["rail"]["shown"] == (width >= 1100), m
        assert m["sidebar"]["shown"] and m["sidebar"]["w"] > 100, "a sidebar the tier collapsed comes back when there is room: %s" % m

        # an overlay left open does not follow the window into the pinned tier
        page.set_viewport_size({"width": 1024, "height": 820})
        _settle(page)
        page.tap("#gadget-rail-open")
        page.set_viewport_size({"width": 1180, "height": 820})
        _settle(page)
        assert page.evaluate("() => !document.querySelector('.grail-open, .grail-scrim-on')")
    finally:
        page.context.close()
