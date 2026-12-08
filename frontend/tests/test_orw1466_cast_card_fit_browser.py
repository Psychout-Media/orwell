"""ORW-1466 - the opened houseguest card (dossier window) shows the whole photo, the name, the status and at least six full lines of biography
without scrolling whenever the viewport is 700 CSS px tall or more; no text line is cut through by an edge; the card does not cover the tile it
was opened from when there is room beside it. Real app + real scripts in headless Chromium with the right sidebar docked and the Cast panel open;
routes stubbed with the documented shapes (a 12-houseguest roster, no model, no auth, throwaway server). Own module so conftest routes it to the
serial browser lane. Set ORW1466_SHOTS=<dir> to save a screenshot per size.

Seen on a large TV (prod, page zoom on): the card was about as tall as the docked Cast panel, the photo filled nearly all of it, only three lines of
biography showed and the fourth was cut through the middle by the window's bottom edge.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

SHOTS = os.environ.get("ORW1466_SHOTS")

# (viewport w, h, device scale factor)
CASES = [(1920, 1080, 1), (1920, 1080, 1.5), (1920, 1080, 2),
         (3840, 2160, 1), (3840, 2160, 1.5), (3840, 2160, 2),
         (1280, 720, 1), (1280, 700, 2),
         (390, 844, 1)]

_BIO = ("Fiona grew up in a city that never sleeps, filming her friends' skate lines on a hand-me-down camcorder, learning to edit on a library "
        "computer and to read a room long before she could read a contract. She sells vintage bikes on weekends, coaches a youth team, and swears "
        "she has never once lied at a card table. Her friends say she is loyal to a fault and her rivals say the fault is the point. ") * 2
_NAMES = ["Fiona Hogue", "Marcus Bell", "Dana Reyes", "Priya Nair", "Tomas Vega", "Lena Park", "Omar Haddad", "Ivy Chen", "Jonah Reed",
          "Sasha Wolfe", "Ruth Adler", "Kofi Mensah"]
ROSTER = [{"id": "player", "name": "Pat Quinn", "status": "active", "isPlayer": True, "portrait": "/api/orwell/portrait/player?v=1"}] + [
    {"id": f"npc:{i}", "name": n, "status": "active", "portrait": f"/api/orwell/portrait/npc:{i}?v=1"} for i, n in enumerate(_NAMES, 1)]


def _png(w=768, h=1024):
    """A tall (3:4) fixture portrait with a border, so a clipped or cropped photo is visible."""
    import struct
    import zlib
    rows = []
    for y in range(h):
        r = bytearray(b"\x00")
        for x in range(w):
            r += bytes((255, 200, 0) if (x < 16 or y < 16 or x >= w - 16 or y >= h - 16) else ((230, 190, 160) if (x - w // 2) ** 2 + (y - h // 2) ** 2 < 220 ** 2 else (40, 90, 120)))
        rows.append(bytes(r))

    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 6)) + chunk(b"IEND", b""))


PNG = _png()


def _j(o, status=200):
    return {"status": status, "content_type": "application/json", "body": json.dumps(o)}


@pytest.fixture(scope="module")
def fe():
    import responsive_matrix as rm
    proc = rm.boot_fe()
    yield rm.FE
    rm.stop_fe(proc)


def _dossier(route):
    rid = route.request.url.rsplit("/", 1)[-1].split("?")[0].replace("%3A", ":")
    hg = next((h for h in ROSTER if h["id"] == rid), None)
    if not hg:
        return route.fulfill(**_j({"found": False}))
    route.fulfill(**_j({"found": True, "id": hg["id"], "name": hg["name"], "status": "active", "isPlayer": False, "portrait": hg["portrait"],
                        "persona": {"biography": _BIO, "vocation": "Bike seller", "hometown": "Los Angeles"},
                        "history": [{"type": "conversation", "content": "A remembered line. " * 5} for _ in range(6)], "deals": [], "alliances": []}))


def _until(page, expr, timeout=10000):
    for _ in range(max(1, timeout // 150)):
        if page.evaluate(expr):
            return
        page.wait_for_timeout(150)
    raise AssertionError("never became true: " + expr)


_MEASURE = r"""() => {
  const w = document.getElementById('orwell-dossier'); const body = w.querySelector('.ow-body');
  const wr = w.getBoundingClientRect(); const br = body.getBoundingClientRect();
  const ph = w.querySelector('.od-portrait'); const pr = ph.getBoundingClientRect();
  const img = w.querySelector('img.od-photo-img'); const ir = img ? img.getBoundingClientRect() : pr;
  const bio = w.querySelector('#od-bio'); const bior = bio.getBoundingClientRect();
  const lh = parseFloat(getComputedStyle(bio).lineHeight) || 18;
  // every text line box of the card; a line is "cut" when the scroll area's top or bottom edge passes through it
  const cut = []; const tw = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
  let n; while ((n = tw.nextNode())) {
    if (!n.textContent.trim()) continue;
    const rg = document.createRange(); rg.selectNodeContents(n);
    for (const r of rg.getClientRects()) {
      if (r.height < 2 || r.width < 2) continue;
      const mid = (r.top + r.bottom) / 2;
      const hid = (r.top < br.top - 1 && r.bottom > br.top + 1) || (r.top < br.bottom - 1 && r.bottom > br.bottom + 1);
      if (hid) cut.push({ t: n.textContent.trim().slice(0, 24), top: r.top, bottom: r.bottom, bodyTop: br.top, bodyBottom: br.bottom, mid });
    }
  }
  const cs = getComputedStyle(body);
  const fade = (cs.maskImage && cs.maskImage !== 'none') || (cs.webkitMaskImage && cs.webkitMaskImage !== 'none');
  const tile = document.querySelector('#orwell-cast .oc-hg[data-id], #orwell-cast .oc-hg');
  return { vw: innerWidth, vh: innerHeight, win: { l: wr.left, t: wr.top, r: wr.right, b: wr.bottom },
    body: { t: br.top, b: br.bottom, scrolls: body.scrollHeight > body.clientHeight + 1, sh: body.scrollHeight, ch: body.clientHeight },
    photo: { t: ir.top, b: ir.bottom, l: ir.left, r: ir.right, w: ir.width, h: ir.height },
    bio: { top: bior.top, bottom: bior.bottom, lh, visible: Math.max(0, Math.min(bior.bottom, br.bottom) - Math.max(bior.top, br.top)) },
    name: (w.querySelector('#od-name') || {}).textContent, status: (w.querySelector('#od-status') || {}).textContent,
    cut, fade: !!fade };
}"""


def _tile_rect(page):
    return page.evaluate("""() => { const t = document.querySelector('#orwell-cast .oc-hg'); if (!t) return null;
      const r = t.getBoundingClientRect(); return { l: r.left, t: r.top, r: r.right, b: r.bottom }; }""")


def _check(m, tile, label):
    assert m["name"] and m["status"], (label, m)
    ph, body = m["photo"], m["body"]
    # the whole photo is in view without scrolling (scrollTop is 0 on open)
    assert ph["t"] >= body["t"] - 1 and ph["b"] <= body["b"] + 1, f"{label}: the photo is cut by the scroll area {m}"
    assert ph["h"] >= 100, f"{label}: the photo is squashed {m}"
    if m["vh"] >= 700:
        # name and status sit above the biography; six full lines of biography are visible without scrolling
        assert m["bio"]["visible"] + 1 >= 6 * m["bio"]["lh"], f"{label}: fewer than six biography lines show without scrolling {m}"
    # no text line is cut through by the scroll area's edge, unless the edge fades out
    assert not m["cut"] or m["fade"], f"{label}: a text line is cut through by an edge {m}"
    # inside the viewport
    w = m["win"]
    assert w["l"] >= -1 and w["t"] >= -1 and w["r"] <= m["vw"] + 1 and w["b"] <= m["vh"] + 1, f"{label}: the window is off-screen {m}"
    # not over the tile it opened from, when there is room beside it
    if tile and m["vw"] >= 700:
        over = w["l"] < tile["r"] and w["r"] > tile["l"] and w["t"] < tile["b"] and w["b"] > tile["t"]
        room_left = tile["l"] >= (w["r"] - w["l"]) + 8
        room_right = m["vw"] - tile["r"] >= (w["r"] - w["l"]) + 8
        assert not (over and (room_left or room_right)), f"{label}: the card covers the tile it was opened from {m} tile={tile}"


@pytest.mark.parametrize("vw,vh,dsf", CASES)
def test_cast_card_fits_beside_a_docked_cast_panel(fe, vw, vh, dsf):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            ctx = browser.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=dsf, has_touch=vw < 800)
            page = ctx.new_page()
            page.route("**/api/orwell/state", lambda r: r.fulfill(**_j({"started": True, "asleep": []})))
            page.route("**/api/orwell/status", lambda r: r.fulfill(**_j({})))
            page.route("**/api/orwell/whereabouts", lambda r: r.fulfill(**_j({"whereabouts": {"room": "kitchen", "present": []}})))
            page.route("**/api/orwell/roster", lambda r: r.fulfill(**_j({"roster": ROSTER, "imagesAvailable": True})))
            page.route("**/api/orwell/dossier/**", _dossier)
            page.route("**/api/orwell/portrait/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
            page.goto(fe, wait_until="domcontentloaded")
            _until(page, "!!(window.OrwellDossier && window.OrwellWindowKit && document.getElementById('sidebar-cast-btn'))", 20000)
            page.evaluate("document.getElementById('sidebar-cast-btn').click()")
            page.wait_for_selector("#orwell-cast", timeout=15000)
            if vw >= 800:
                # dock it into the right sidebar (the kit's own titlebar toggle)
                page.evaluate("() => { const b = document.querySelector('#orwell-cast .ow-dock'); if (b && !b.disabled) b.click(); }")
                _until(page, "!!document.querySelector('#orwell-cast.ow-docked')", 8000)
            _until(page, "document.querySelectorAll('#orwell-cast .oc-hg img, #orwell-cast .oc-hg .oc-portrait').length >= 3", 15000)
            page.wait_for_timeout(500)
            tile = _tile_rect(page)
            page.evaluate("() => document.querySelector('#orwell-cast .oc-hg').click()")
            page.wait_for_selector("#orwell-dossier #od-name:visible", timeout=10000)
            _until(page, "((document.querySelector('#orwell-dossier #od-name')||{}).textContent||'').length > 0", 10000)
            _until(page, "(() => { const i = document.querySelector('#orwell-dossier img.od-photo-img'); return !!(i && i.complete && i.naturalWidth > 0); })()", 15000)
            # ORW-1407: on a phone the card slides up as a sheet; measure only after the slide has ended.
            _until(page, "(() => { const e = document.getElementById('orwell-dossier'); return !e.classList.contains('ow-anim-sheet-in') && e.getAnimations().length === 0; })()", 8000)
            # settle: the window box stops moving
            prev = None
            for _ in range(40):
                cur = page.evaluate("(() => { const r = document.getElementById('orwell-dossier').getBoundingClientRect(); return [r.left, r.top, r.width, r.height].join(); })()")
                if cur == prev:
                    break
                prev = cur
                page.wait_for_timeout(150)
            # ORW-1551: the re-clamp runs on a later frame, so a still box can be one not yet clamped. A window that stays off-screen still fails in _check.
            try:
                _until(page, "(() => { const r = document.getElementById('orwell-dossier').getBoundingClientRect(); return r.top >= -1 && r.bottom <= window.innerHeight + 1; })()", 8000)
            except Exception:
                pass
            m = page.evaluate(_MEASURE)
            if SHOTS:
                os.makedirs(SHOTS, exist_ok=True)
                page.screenshot(path=os.path.join(SHOTS, f"{os.environ.get('ORW1466_TAG', 'run')}-{vw}x{vh}-dsf{dsf}.png"), timeout=90000)
            _check(m, tile, f"{vw}x{vh}@{dsf}")
        finally:
            browser.close()
