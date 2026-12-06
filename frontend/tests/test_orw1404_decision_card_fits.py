"""ORW-1404: a binding decision card is never clipped. In a REAL browser at the card's own sizes the title and badge are whole, the card has ONE scroll container (no scroll inside a scroll), the Confirm
button is on screen and the composer stays on screen. Auto-marked ``browser`` by conftest. No names: roles only."""
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

import pytest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

from _ports import free_port as _free_port

#: (label, width, height, root font percent). 640x360 is 1280x720 at 200% browser zoom.
SIZES = [("laptop", 1280, 720, 100), ("tv", 1920, 1080, 100), ("phone", 390, 844, 100), ("phone-small", 375, 667, 100),
         ("tablet", 820, 1180, 100), ("zoom-200", 640, 360, 100), ("phone-text-200", 390, 844, 200)]


@pytest.fixture(scope="module")
def _app():
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except Exception:
        pytest.skip("playwright not installed")
    tmp = tempfile.mkdtemp(prefix="orwell-1404-")
    env = dict(os.environ, ORWELL_GAME_BUILD="1", AUTH_ENABLED="false", LOCALHOST_BYPASS="true", DATABASE_URL="sqlite:///" + os.path.join(tmp, "app.db"))
    port = _free_port()
    log = open(os.path.join(tmp, "fe.log"), "w")
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port)], cwd=FRONTEND, env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    for _ in range(600):
        if proc.poll() is not None:
            raise RuntimeError(f"uvicorn exited early; see {tmp}/fe.log")
        try:
            urllib.request.urlopen(base + "/openapi.json", timeout=2)
            break
        except Exception:
            time.sleep(0.2)
    else:
        proc.kill()
        raise RuntimeError("server never became ready")
    yield base
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()


_DISPATCH = """() => {
  const options = []; for (let i = 1; i <= 9; i++) options.push({ id: 'npc:' + i, name: 'Houseguest Number ' + i });
  window.dispatchEvent(new CustomEvent('orwell:pending', { detail: { pending: { kind: 'nominations', binding: true, pick: 2, options,
    prompt: 'You hold the power this week. Choose the two houseguests you are putting up for eviction. This locks in once you confirm it.' } } }));
}"""

_MEASURE = """() => {
  const card = document.getElementById('orwell-decision-card');
  const confirm = card.querySelector('.odec-confirm');
  const clip = (el) => {  // the visible box of el: its rect cut by every clipping ancestor and the viewport
    const r = el.getBoundingClientRect();
    let t = Math.max(r.top, 0), b = Math.min(r.bottom, innerHeight), l = Math.max(r.left, 0), rr = Math.min(r.right, innerWidth);
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      const s = getComputedStyle(p);
      if (s.overflowY !== 'visible' || s.overflowX !== 'visible') { const q = p.getBoundingClientRect(); t = Math.max(t, q.top); b = Math.min(b, q.bottom); l = Math.max(l, q.left); rr = Math.min(rr, q.right); }
    }
    return { cutY: Math.max(0, r.height - (b - t)), cutX: Math.max(0, r.width - (rr - l)) };
  };
  const scrolls = (el) => { const s = getComputedStyle(el); return /(auto|scroll)/.test(s.overflowY) && el.scrollHeight > el.clientHeight + 1; };
  const nested = [];
  for (const el of card.querySelectorAll('*')) if (scrolls(el)) nested.push(el.className);
  const chain = [];
  for (let p = card; p && p !== document.body; p = p.parentElement) if (scrolls(p)) chain.push(p.id || p.className);
  const composer = document.querySelector('.chat-input-bar') || document.getElementById('chat-bar');
  const body = card.closest('.ow-sheet-body');
  if (body) body.scrollTop = 0;
  return { title: clip(card.querySelector('.odec-title')), badge: clip(card.querySelector('.odec-risk-badge')), confirm: clip(confirm),
           composer: composer ? clip(composer) : null, innerScrolls: nested, outerScrolls: chain, sideways: body ? body.scrollWidth - body.clientWidth : 0 };
}"""


@pytest.mark.parametrize("label,width,height,font", SIZES, ids=[s[0] for s in SIZES])
def test_a_binding_decision_card_is_whole_with_one_scroll(_app, label, width, height, font):
    from playwright.sync_api import sync_playwright
    from _no_engine_page import ready

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": height})
        page.goto(_app, wait_until="domcontentloaded")
        ready(page)
        if font != 100:
            page.add_style_tag(content=f"html {{ font-size: {font}% !important; }}")
        page.wait_for_function("() => !!window.OrwellSheetKit")
        page.evaluate(_DISPATCH)
        page.wait_for_selector("#orwell-decision-card .odec-confirm", timeout=5000)
        page.wait_for_timeout(600)  # the sheet's entry animation (.22s): measure the settled card
        m = page.evaluate(_MEASURE)
        shots = os.environ.get("ORWELL_1404_SHOTS")
        if shots:
            page.screenshot(path=os.path.join(shots, f"{label}.png"))
        browser.close()

    assert m["title"]["cutY"] <= 1 and m["badge"]["cutY"] <= 1 and m["badge"]["cutX"] <= 1, m
    assert not m["innerScrolls"] and len(m["outerScrolls"]) <= 1, m
    assert m["confirm"]["cutY"] <= 1, m
    assert m["composer"] is None or m["composer"]["cutY"] <= 1, m
    assert m["sideways"] <= 1, m


def test_the_grabber_moves_the_sheet_between_medium_and_large(_app):
    from playwright.sync_api import sync_playwright
    from _no_engine_page import ready

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.goto(_app, wait_until="domcontentloaded")
        ready(page)
        page.wait_for_function("() => !!window.OrwellSheetKit")
        page.evaluate(_DISPATCH)
        page.wait_for_selector("#orwell-decision-card .odec-confirm", timeout=5000)
        grab = "#orwell-decision-sheet .ow-sheet-grabber"
        height = "() => document.getElementById('orwell-decision-sheet').getBoundingClientRect().height"
        medium = page.evaluate(height)
        page.click(grab)
        large = page.evaluate(height)
        expanded = page.get_attribute(grab, "aria-expanded")
        page.focus(grab)
        page.keyboard.press("Enter")
        back = page.evaluate(height)
        browser.close()

    assert large > medium + 50 and expanded == "true", (medium, large, expanded)
    assert abs(back - medium) <= 1, (medium, back)
