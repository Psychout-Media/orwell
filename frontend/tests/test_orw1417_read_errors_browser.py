"""ORW-1417 (HIG class T): a window whose read failed says so, with Retry and role=alert, never the empty-state words.

Hall of Fame, the Cast, the houseguest card and What You Know, in a real Chromium against the real app. A "failed" read is both a
non-OK answer and the route's own fail-soft body (`unavailable: true`). Roles only; no model, no engine.
"""
import pytest

from test_orw1204_waits_browser import _boot_app, _click_retry, _json, _open, _stop, _wait_state, _app_stubs

sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright


@pytest.fixture(scope="module")
def base():
    proc, url = _boot_app(False)
    yield url
    _stop(proc)


@pytest.fixture(scope="module")
def browser():
    from _chromium import chromium_path
    with sync_playwright() as pw:
        kw = {"args": ["--no-sandbox"]}
        path = chromium_path()
        if path:
            kw["executable_path"] = path
        b = pw.chromium.launch(**kw)
        yield b
        b.close()


@pytest.fixture()
def page(browser):
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    pg = ctx.new_page()
    yield pg
    ctx.close()


class Answer:
    """The route's answer, swappable mid-test."""

    def __init__(self, page, pattern, body, status=200):
        self.body, self.status = body, status
        page.route(pattern, lambda r: r.fulfill(**_json(self.body, self.status)))

    def set(self, body, status=200):
        self.body, self.status = body, status


def _panel(pg, win):
    return pg.evaluate("""(id) => { const w = document.getElementById(id); if (!w) return null;
        const shown = (e) => !!e && e.getClientRects().length > 0;
        const s = w.querySelector('.op-status');
        return { text: w.innerText, state: s && s.getAttribute('data-state'), role: s && s.getAttribute('role'),
                 retry: !!(s && shown(s.querySelector('[data-op-retry]'))) }; }""", win)


def _assert_failed(pg, win, words, *never):
    sel = f"#{win} .op-status"
    _wait_state(pg, "error", sel=sel)
    p = _panel(pg, win)
    assert words in p["text"] and p["role"] == "alert" and p["retry"], p
    for n in never:
        assert n not in p["text"], p


def _wait_text(pg, win, text):
    pg.wait_for_function("([id, t]) => { const w = document.getElementById(id); return !!w && w.innerText.includes(t) && !w.querySelector('.op-status[data-state=error]'); }",
                         arg=[win, text], timeout=8000)


FAILS = [({}, 500), ({"seasons": [], "roster": [], "items": [], "found": False, "unavailable": True}, 200)]


def _hall(pg, base):
    _app_stubs(pg)
    _open(pg, base, wait="document.getElementById('sidebar-hall-btn') && window.OrwellWindowKit")
    pg.eval_on_selector("#sidebar-hall-btn", "e => e.click()")


@pytest.mark.parametrize("body,status", FAILS)
def test_hall_of_fame_failed_read_is_not_an_empty_hall(page, base, body, status):
    a = Answer(page, "**/api/orwell/hall-of-fame", body, status)
    _hall(page, base)
    _assert_failed(page, "orwell-hall-of-fame", "The Hall of Fame didn't load.", "No seasons yet.")
    a.set({"seasons": [{"season": 1, "result": "won", "winnerName": "Winner"}]})
    _click_retry(page, "#orwell-hall-of-fame [data-op-retry]")
    _wait_text(page, "orwell-hall-of-fame", "Season 1")


def test_hall_of_fame_real_empty_hall_still_says_so(page, base):
    Answer(page, "**/api/orwell/hall-of-fame", {"seasons": []})
    _hall(page, base)
    _wait_text(page, "orwell-hall-of-fame", "No seasons yet.")


@pytest.mark.parametrize("body,status", FAILS)
def test_cast_failed_read_has_retry(page, base, body, status):
    _app_stubs(page)
    a = Answer(page, "**/api/orwell/roster", body, status)  # registered after the stubs, so it wins
    _open(page, base, wait="window._orwellCastEnsure && window.OrwellWindowKit")
    page.evaluate("() => window._orwellCastEnsure()")
    _assert_failed(page, "orwell-cast", "The cast list didn't load.", "hasn't moved in")
    a.set({"roster": [{"id": "npc:1", "name": "Houseguest One", "status": "active"}]})
    _click_retry(page, "#orwell-cast [data-op-retry]")
    _wait_text(page, "orwell-cast", "Houseguest One")


def _card(pg, base, hg):
    pg.evaluate("(id) => window.OrwellDossier.open(id)", hg)


@pytest.mark.parametrize("body,status", FAILS)
def test_cast_card_failed_read_has_retry(page, base, body, status):
    _app_stubs(page)
    a = Answer(page, "**/api/orwell/dossier/*", body, status)
    _open(page, base, wait="window.OrwellDossier && window.OrwellWindowKit")
    _card(page, base, "npc:1")
    _assert_failed(page, "orwell-dossier", "The dossier didn't load.", "no dossier for")
    a.set({"found": True, "id": "npc:1", "name": "Houseguest One", "status": "active"})
    _click_retry(page, "#orwell-dossier [data-op-retry]")
    _wait_text(page, "orwell-dossier", "Houseguest One")


def test_cast_card_unknown_houseguest_is_not_called_offline(page, base):
    _app_stubs(page)
    Answer(page, "**/api/orwell/dossier/*", {"found": False})
    _open(page, base, wait="window.OrwellDossier && window.OrwellWindowKit")
    _card(page, base, "npc:9")
    _wait_text(page, "orwell-dossier", "There's no dossier for this houseguest.")
    assert "offline" not in _panel(page, "orwell-dossier")["text"]


def test_cast_card_never_shows_the_last_houseguest_under_another_ones_failure(page, base):
    _app_stubs(page)
    a = Answer(page, "**/api/orwell/dossier/*", {"found": True, "id": "npc:1", "name": "Houseguest One", "status": "active"})
    _open(page, base, wait="window.OrwellDossier && window.OrwellWindowKit")
    _card(page, base, "npc:1")
    _wait_text(page, "orwell-dossier", "Houseguest One")
    a.set({}, 500)
    _card(page, base, "npc:2")
    _assert_failed(page, "orwell-dossier", "The dossier didn't load.", "Houseguest One")


def test_memory_wall_fail_soft_body_is_not_an_empty_memory(page, base):
    _app_stubs(page)
    Answer(page, "**/api/orwell/knowledge", {"started": False, "items": [], "unavailable": True})
    _open(page, base, wait="window._orwellMemoryOpen && window.OrwellWindowKit")
    page.evaluate("() => window._orwellMemoryOpen()")
    _assert_failed(page, "orwell-memory", "The memory wall didn't load.", "haven't learned anything")
