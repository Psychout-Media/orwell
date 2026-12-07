"""ORW-1418 - a kit window's text stays readable whatever is behind its glass (HIG Materials; WCAG 1.4.3).

Real app + real scripts in headless Chromium, the routes stubbed with the documented shapes (no engine, no model). What You Know and the cast card are
opened and read from RENDERED PIXELS: (1) a solid black and then a solid white plate is laid directly under the window, and what shows through its body
must be next to indistinguishable (nothing behind can be read); (2) with the black plate (the worst case) every line of text in the window clears 4.5:1.
Set ORW1418_SHOTS=<dir> to save a screenshot per case. Own module so conftest routes it to the serial browser lane.
"""
import io
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

SHOTS = os.environ.get("ORW1418_SHOTS")
_LINE = "A remembered line about who said what in the kitchen last night."
KNOWLEDGE = {"items": [{"subject": {"id": "npc:%d" % i, "name": "Houseguest %d" % i}, "content": _LINE, "source": src}
                       for i, src in enumerate(("told", "overheard", "witnessed"), 1)]}
DOSSIER = {"found": True, "id": "npc:1", "name": "Houseguest 1", "status": "active", "isPlayer": False,
           "persona": {"biography": _LINE * 2, "vocation": "Bike seller"}, "history": [{"type": "conversation", "content": _LINE} for _ in range(3)], "deals": [], "alliances": []}
WINDOWS = {
    "orwell-memory": ("() => { window._orwellMemoryOpen(); }", "#orwell-memory .ofl-source",
                      ".ofl-source, .ofl-text, .omw-intro"),
    "orwell-dossier": ("() => { window.OrwellDossier.open('npc:1', document.activeElement); }", "#orwell-dossier .ofl-text",
                       ".ofl-source, .ofl-text, .od-status, .od-h, .od-bio, .od-fact b, .od-empty"),
}
CASES = [(w, h, win) for w, h in ((1280, 720), (820, 1180), (390, 844)) for win in WINDOWS]


@pytest.fixture(scope="module")
def fe():
    import responsive_matrix as rm
    proc = rm.boot_fe()
    yield rm.FE
    rm.stop_fe(proc)


def _j(o):
    return {"status": 200, "content_type": "application/json", "body": json.dumps(o)}


def _lum(c):
    def lin(v):
        v /= 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(c[0]) + 0.7152 * lin(c[1]) + 0.0722 * lin(c[2])


def _ratio(a, b):
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# A plate directly under the window: above the rest of the app, below the window.
_PLATE = """([id, colour]) => {
  let p = document.getElementById('orw1418-plate');
  if (!p) { p = document.createElement('div'); p.id = 'orw1418-plate'; document.getElementById(id).before(p); }
  const z = parseInt(getComputedStyle(document.getElementById(id)).zIndex, 10) || 1;
  p.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:' + (z - 1) + ';background:' + colour;
}"""

# Every shown line: its box and its ink as the eye gets it (colour alpha x every opacity up to the window).
_LINES = r"""([id, sel]) => {
  const win = document.getElementById(id); const body = win.querySelector('.ow-body').getBoundingClientRect();
  const out = [];
  win.querySelectorAll(sel).forEach((el) => {
    const r = el.getBoundingClientRect();
    if (!el.textContent.trim() || r.top < body.top || r.bottom > body.bottom) return;
    const range = document.createRange(); range.selectNodeContents(el);
    const t = range.getClientRects()[0];
    const c = getComputedStyle(el).color.match(/[\d.]+/g).map(Number);
    const srgb = getComputedStyle(el).color.startsWith('color(');
    let a = c.length > 3 ? c[3] : 1;
    for (let n = el; n && n !== win.parentNode; n = n.parentElement) a *= parseFloat(getComputedStyle(n).opacity);
    out.push({ cls: el.className, ink: c.slice(0, 3).map((v) => srgb ? v * 255 : v), a, x: t.left, y: t.top, w: t.width, h: t.height });
  });
  return out;
}"""


def _shot(page):
    from PIL import Image
    return Image.open(io.BytesIO(page.screenshot())).convert("RGB")


@pytest.mark.parametrize("vw,vh,win", CASES)
def test_window_text_reads_whatever_is_behind(fe, vw, vh, win):
    sync_api = pytest.importorskip("playwright.sync_api")
    pytest.importorskip("PIL")
    opener, ready, sel = WINDOWS[win]
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            ctx = browser.new_context(viewport={"width": vw, "height": vh}, has_touch=vw < 900, reduced_motion="reduce", bypass_csp=True)
            page = ctx.new_page()
            page.route("**/api/orwell/state", lambda r: r.fulfill(**_j({"started": True, "asleep": []})))
            page.route("**/api/orwell/knowledge**", lambda r: r.fulfill(**_j(KNOWLEDGE)))
            page.route("**/api/orwell/dossier/**", lambda r: r.fulfill(**_j(DOSSIER)))
            page.goto(fe, wait_until="domcontentloaded")
            page.wait_for_function("!!(window._orwellMemoryOpen && window.OrwellDossier && window.OrwellWindowKit)", timeout=20000)
            page.wait_for_function("!document.getElementById('app-loader')", timeout=30000)
            page.evaluate(opener)
            page.wait_for_selector(ready, timeout=15000)
            page.wait_for_function("(id) => document.getElementById(id).getAnimations({subtree: true}).length === 0", arg=win, timeout=10000)
            page.wait_for_timeout(600)
            assert page.evaluate("document.body.classList.contains('theme-frosted')"), "the default glass theme is what this pins"

            lines = page.evaluate(_LINES, [win, sel])
            assert lines, "no text line is in view"
            page.evaluate(_PLATE, [win, "#fff"])
            page.wait_for_timeout(250)
            on_white = _shot(page)
            page.evaluate(_PLATE, [win, "#000"])
            page.wait_for_timeout(250)
            on_black = _shot(page)
            if SHOTS:
                os.makedirs(SHOTS, exist_ok=True)
                on_white.save(os.path.join(SHOTS, f"{win}-{vw}x{vh}-on-white.png"))
                on_black.save(os.path.join(SHOTS, f"{win}-{vw}x{vh}-on-black.png"))

            for line in lines:
                # the glass just right of the line's own text box, where no ink is: the body's padding column
                box = page.evaluate("(id) => { const r = document.getElementById(id).querySelector('.ow-body').getBoundingClientRect(); return [r.left, r.right]; }", win)
                x, y = int(box[0]) + 3, int(line["y"] + line["h"] / 2)
                white, black = on_white.getpixel((x, y)), on_black.getpixel((x, y))
                through = _ratio(white, black)
                assert through <= 1.25, f"{win} {vw}x{vh}: what is behind shows through the glass {through:.2f}:1 (white {white}, black {black})"
                ink = [line["a"] * f + (1 - line["a"]) * b for f, b in zip(line["ink"], black)]
                got = _ratio(ink, black)
                assert got >= 4.5, f"{win} {vw}x{vh}: .{line['cls']} reads {got:.2f}:1 (ink {line['ink']} a={line['a']:.2f} on {black})"
        finally:
            browser.close()
