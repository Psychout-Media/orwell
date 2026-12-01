"""ORW-1204 slice 2: every wait the slice-1 audit marked "owner" now runs on the shared status component (OrwellProgress), in a real Chromium
against the real app. One block per wait, each with NORMAL (a line within 300 ms of the start, gone on success), SLOW ("taking longer than
usual" plus a button) and ERROR (a plain message with Retry that works). Held requests: a route handler parks the request and the test
releases it, so timing is the page's own and nothing sleeps inside a handler.

These fail on the slice-1 base (the screens show their old one-liners or nothing) and pass with the component wired. Roles only; no model.
"""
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
STATUS = ".op-status"
SLOW_MS = 400  # the test hook window.__OP_SLOW_MS shortens every slow limit


def _boot_app(auth):
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except Exception:
        pytest.skip("playwright not installed")
    env = dict(
        os.environ, ORWELL_GAME_BUILD="1", AUTH_ENABLED="true" if auth else "false", LOCALHOST_BYPASS="true",
        PLAYWRIGHT_BROWSERS_PATH=os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/opt/pw-browsers"),
        DATABASE_URL="sqlite:///" + os.path.join(tempfile.mkdtemp(prefix="orwell-1204w-"), "app.db"),
    )
    port = free_port()
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port)],
                            cwd=FRONTEND, env=env, stdout=open(f"/tmp/fe-orw1204w-{port}.log", "w"), stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    for _ in range(600):
        if proc.poll() is not None:
            pytest.skip(f"uvicorn exited early; see /tmp/fe-orw1204w-{port}.log")
        try:
            urllib.request.urlopen(url + "/openapi.json", timeout=2)
            break
        except Exception:
            time.sleep(0.2)
    else:
        proc.terminate()
        pytest.skip("server never became ready")
    return proc, url


def _stop(proc):
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()


@pytest.fixture(scope="module")
def base():
    proc, url = _boot_app(False)
    yield url
    _stop(proc)


@pytest.fixture(scope="module")
def auth_base():
    proc, url = _boot_app(True)
    yield url
    _stop(proc)


@pytest.fixture(scope="module")
def browser():
    from _chromium import chromium_path
    from playwright.sync_api import sync_playwright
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
    ctx.add_init_script(f"window.__OP_SLOW_MS = {SLOW_MS};")
    pg = ctx.new_page()
    yield pg
    ctx.close()


def _json(body, status=200):
    return {"status": status, "content_type": "application/json", "body": json.dumps(body)}


class Held:
    """Park every request matching `pattern`; the test answers them later (fulfill / abort)."""

    def __init__(self, page, pattern):
        self.q = []
        self.n = 0
        page.route(pattern, self._take)

    def _take(self, route):
        self.n += 1
        self.q.append(route)

    def wait(self, page, count=1, timeout=8000):
        t0 = time.time()
        while len(self.q) < count:
            if (time.time() - t0) * 1000 > timeout:
                raise AssertionError(f"request never arrived ({self.n} seen)")
            page.wait_for_timeout(50)

    def ok(self, body, status=200):
        self.q.pop(0).fulfill(**_json(body, status))

    def abort(self):
        self.q.pop(0).abort()


def _line(pg, sel=STATUS):
    return pg.evaluate("(sel) => { const e = document.querySelector(sel); return e ? { text: e.textContent, state: e.getAttribute('data-state'), role: e.getAttribute('role'), retry: !!e.querySelector('[data-op-retry]') } : null; }", sel)


def _click_retry(pg, sel):
    # a DOM click: the engine notice banner can sit over the button in a stubbed app, and the point is what Retry does, not hit-testing
    pg.eval_on_selector(sel, "e => e.click()")


def _timed_line(pg, action, sel, arg=None):
    """Run `action(arg)` in the page, then poll each frame for `sel`; returns {dt, text}. dt is the page's own time from the action to the line."""
    return pg.evaluate("""async ([src, sel, arg]) => { const t0 = performance.now(); (new Function('a', src))(arg);
        for (let i = 0; i < 120; i++) { const e = document.querySelector(sel); if (e) return { dt: performance.now() - t0, text: e.textContent };
          await new Promise((r) => requestAnimationFrame(r)); }
        return { dt: performance.now() - t0, text: null }; }""", [action, sel, arg])


def _wait_state(pg, state, sel=STATUS, timeout=6000):
    pg.wait_for_function("([sel, st]) => { const e = document.querySelector(sel); return !!e && e.getAttribute('data-state') === st; }", arg=[sel, state], timeout=timeout)


def _gone(pg, sel=STATUS, timeout=6000):
    pg.wait_for_function("(sel) => !document.querySelector(sel)", arg=sel, timeout=timeout)


def _app_stubs(pg, state=None):
    pg.route("**/api/orwell/state", lambda r: r.fulfill(**_json(state or {"started": True, "asleep": []})))
    pg.route("**/api/orwell/status", lambda r: r.fulfill(**_json({"pending": None})))
    pg.route("**/api/orwell/roster", lambda r: r.fulfill(**_json({"roster": []})))
    pg.route("**/api/orwell/whereabouts", lambda r: r.fulfill(**_json({"whereabouts": {"room": "kitchen", "present": []}})))


def _open(pg, base, path="/", wait="window.OrwellProgress && document.getElementById('chat-history')"):
    pg.goto(base + path, wait_until="domcontentloaded")
    pg.wait_for_function(f"() => !!({wait})", timeout=20000)


# ── 1. sign-in (login.html) ─────────────────────────────────────────────────
def _login(pg, base):
    pg.route("**/api/auth/status", lambda r: r.fulfill(**_json({"configured": True, "signup_enabled": False, "auth_enabled": True})))
    pg.goto(base + "/login", wait_until="domcontentloaded")
    pg.wait_for_selector("#submitBtn", timeout=15000)
    # the submit handler is attached after the page's own awaits; the status controller is created in the same block just before it
    pg.wait_for_function("() => !!(window.OrwellProgress && window.OrwellProgress.get('login'))", timeout=15000)
    pg.fill("#username", "someone")
    pg.fill("#password", "a-password-1")


def test_login_normal_shows_signing_in_within_300ms_and_a_success_goes_on_to_the_app(page, auth_base):
    h = Held(page, "**/api/auth/login")
    _login(page, auth_base)
    t = page.evaluate("""() => { const t0 = performance.now(); document.getElementById('submitBtn').click();
        const e = document.querySelector('#login-progress .op-status'); return { dt: performance.now() - t0, text: e && e.textContent }; }""")
    assert t["text"] and "Signing in" in t["text"] and t["dt"] < 300
    h.wait(page)
    h.ok({"ok": True})
    # success keeps the line up until the page navigates on (it is the wait for the app)
    assert _line(page)["state"] in ("working", "stage", "slow")


def test_login_slow_says_taking_longer_with_a_button(page, auth_base):
    h = Held(page, "**/api/auth/login")
    _login(page, auth_base)
    page.click("#submitBtn")
    h.wait(page)
    _wait_state(page, "slow")
    ln = _line(page)
    assert "taking longer" in ln["text"].lower() and ln["retry"]


def test_login_error_is_plain_with_retry_that_resubmits(page, auth_base):
    h = Held(page, "**/api/auth/login")
    _login(page, auth_base)
    page.click("#submitBtn")
    h.wait(page)
    h.abort()
    _wait_state(page, "error")
    ln = _line(page)
    assert ln["role"] == "alert" and "reach the server" in ln["text"] and ln["retry"]
    page.click(".op-status [data-op-retry]")
    h.wait(page)  # the Retry sent the sign-in again
    assert h.n == 2
    h.ok({"detail": "Invalid credentials"}, 401)
    _wait_state(page, "error")
    assert "didn't go through" in _line(page)["text"]


# ── 2. boot (#app-loader) ───────────────────────────────────────────────────
def test_boot_loader_says_loading_the_house_then_slow(page, base):
    h = Held(page, "**/api/auth/status")
    Held(page, "**/api/sessions*")  # a slow boot: the sessions load is what removes the loader, so it stays up however fast the machine is
    page.goto(base + "/", wait_until="domcontentloaded")
    page.wait_for_selector("#app-loader .op-status", timeout=5000)
    assert "Loading the house" in _line(page, "#app-loader .op-status")["text"]
    _wait_state(page, "slow", "#app-loader .op-status")
    assert "taking longer" in _line(page, "#app-loader .op-status")["text"].lower()
    h.ok({"auth_enabled": False, "username": ""})


def test_boot_error_stays_up_with_a_plain_message_and_reload(page, base):
    h = Held(page, "**/api/auth/status")
    Held(page, "**/api/sessions*")  # the sessions load must not be what ends the wait
    page.goto(base + "/", wait_until="domcontentloaded")
    page.wait_for_selector("#app-loader .op-status", timeout=5000)
    h.wait(page)
    h.abort()
    _wait_state(page, "error", "#app-loader .op-status")
    page.wait_for_timeout(5600)  # past the loader's own 5 s fade: it must still be up
    assert page.query_selector("#app-loader") is not None
    ln = _line(page, "#app-loader .op-status")
    assert ln["role"] == "alert" and "reach the server" in ln["text"] and ln["retry"]
    page.unroute("**/api/auth/status")
    with page.expect_navigation(timeout=15000):
        _click_retry(page, "#app-loader [data-op-retry]")


# ── 3. headshot studio ──────────────────────────────────────────────────────
def _studio(pg, base):
    _app_stubs(pg)
    pg.route("**/api/orwell/portrait/intake", lambda r: r.fulfill(**_json({"present": True, "mode": "reference", "finalized": False})) if r.request.method == "GET" else r.fulfill(**_json({"ok": True})))
    pg.route("**/api/orwell/portrait/library*", lambda r: r.fulfill(**_json({"library": []})))
    gen = Held(pg, "**/api/orwell/portrait/studio/generate*")  # ORW-1213 adds ?reuse=1
    _open(pg, base, wait="window.OrwellHeadshotStudio")
    pg.evaluate("() => { const d = document.createElement('div'); d.id = 'hs-host'; document.body.appendChild(d); window.OrwellHeadshotStudio.mount(d, {}); }")
    pg.wait_for_selector("#hs-studio:not([disabled])", timeout=10000)
    return gen


_HS = "#hs-host .op-status"
_CANDS = {"generated": 3, "candidates": [{"index": i, "url": f"/x/{i}.png"} for i in range(3)]}


def test_headshot_normal_generating_within_300ms_then_gone(page, base):
    gen = _studio(page, base)
    t = page.evaluate("""() => { const t0 = performance.now(); document.getElementById('hs-studio').click();
        const e = document.querySelector('#hs-host .op-status'); return { dt: performance.now() - t0, text: e && e.textContent }; }""")
    assert t["text"] and "Generating 3 studio options" in t["text"] and t["dt"] < 300
    gen.wait(page)
    gen.ok(_CANDS)
    _gone(page, _HS)


def test_headshot_slow_says_taking_longer_with_a_button(page, base):
    gen = _studio(page, base)
    page.click("#hs-studio")
    gen.wait(page)
    _wait_state(page, "slow", _HS)
    ln = _line(page, _HS)
    assert "taking longer" in ln["text"].lower() and ln["retry"]


def test_headshot_error_plain_with_retry_that_regenerates(page, base):
    gen = _studio(page, base)
    page.click("#hs-studio")
    gen.wait(page)
    gen.ok({"generated": 0, "reason": "The photo service is offline."})  # the server answered: no options
    _wait_state(page, "error", _HS)
    ln = _line(page, _HS)
    assert ln["role"] == "alert" and "couldn't make options" in ln["text"] and ln["retry"]
    page.eval_on_selector(_HS + " [data-op-retry]", "e => e.click()")  # the engine notice banner can sit over the button
    gen.wait(page)
    gen.ok(_CANDS)
    _gone(page, _HS)


def test_headshot_a_lost_response_keeps_the_line_up_then_ends_with_retry(page, base):
    # ORW-1213: a dropped request is not "offline" - the studio polls for the run; the status line says how that wait ended.
    gen = _studio(page, base)
    page.click("#hs-studio")
    gen.wait(page)
    gen.abort()
    _wait_state(page, "error", _HS)  # the poll found no options and no run in flight
    ln = _line(page, _HS)
    assert "couldn't make options" in ln["text"] and ln["retry"]
    page.eval_on_selector(_HS + " [data-op-retry]", "e => e.click()")  # the engine notice banner can sit over the button
    gen.wait(page)
    gen.ok(_CANDS)
    _gone(page, _HS)


# ── 4. recap (retrospective window) ─────────────────────────────────────────
_RECAP = {"finished": True, "winner": {"id": "npc:1", "name": "W"}, "weeksPlayed": 14, "placement": "jury", "highlights": ["Week 1: a vote"]}
_OK_STAGE = {"type": "stage", "v": 1, "job": "recap", "stage": "writing", "state": "done", "label": "Writing the recap"}
_ERR_STAGE = {"type": "stage", "v": 1, "job": "recap", "stage": "writing", "state": "error", "label": "Writing the recap", "message": "The recap could not be written. Try again."}
_WIN = ".ow-wait-host .op-status"


def _recap_open(pg, base):
    _app_stubs(pg)
    pg.route("**/api/orwell/retrospective*", lambda r: r.fulfill(**_json({"detail": "sealed"}, 404)))
    pg.route("**/api/orwell/recap*", lambda r: r.fulfill(**_json({"recap": _RECAP, "stage": _OK_STAGE})))
    _open(pg, base, wait="window._orwellRetroTick")
    pg.wait_for_selector("#orwell-retro", state="attached", timeout=15000)
    pg.unroute("**/api/orwell/recap*")
    return Held(pg, "**/api/orwell/recap*")


def test_recap_normal_writing_the_recap_then_gone(page, base):
    h = _recap_open(page, base)
    page.evaluate("() => { _orwellRetroTick(); }")
    h.wait(page)
    page.wait_for_selector(_WIN, timeout=3000)  # past the 200 ms threshold, a line
    assert "Writing the recap" in _line(page, _WIN)["text"]
    h.ok({"recap": _RECAP, "stage": _OK_STAGE})
    _gone(page, _WIN)


def test_recap_slow_says_taking_longer_with_a_button(page, base):
    h = _recap_open(page, base)
    page.evaluate("() => { _orwellRetroTick(); }")
    h.wait(page)
    _wait_state(page, "slow", _WIN)
    ln = _line(page, _WIN)
    assert "taking longer" in ln["text"].lower() and ln["retry"]


def test_recap_error_says_what_failed_with_retry_that_reloads_it(page, base):
    h = _recap_open(page, base)
    page.evaluate("() => { _orwellRetroTick(); }")
    h.wait(page)
    h.ok({"recap": None, "stage": _ERR_STAGE})  # the server's own stage event: the recap could not be written
    _wait_state(page, "error", _WIN)
    ln = _line(page, _WIN)
    assert ln["role"] == "alert" and "could not be written" in ln["text"] and ln["retry"]
    _click_retry(page, _WIN + " [data-op-retry]")
    h.wait(page)
    h.ok({"recap": _RECAP, "stage": _OK_STAGE})
    _gone(page, _WIN)


# ── 5. finale ───────────────────────────────────────────────────────────────
_FINALE = {"stage": "statements", "finalists": [{"id": "npc:1", "name": "Role One"}, {"id": "npc:2", "name": "Role Two"}], "reveals": []}


def _finale_open(pg, base):
    _app_stubs(pg)
    pg.route("**/api/orwell/finale*", lambda r: r.fulfill(**_json({"finale": _FINALE})))
    _open(pg, base, wait="window.orwellRefreshFinale")
    pg.evaluate("() => window._orwellFinaleEnsure()")
    pg.evaluate("() => window.orwellRefreshFinale()")
    pg.wait_for_selector("#orwell-finale", state="attached", timeout=10000)
    pg.wait_for_timeout(500)
    pg.unroute("**/api/orwell/finale*")
    return Held(pg, "**/api/orwell/finale*")


def test_finale_normal_loading_line_then_gone(page, base):
    h = _finale_open(page, base)
    page.evaluate("() => { window.orwellRefreshFinale(); }")
    h.wait(page)
    page.wait_for_selector(_WIN, timeout=3000)
    assert "Loading the finale" in _line(page, _WIN)["text"]
    h.ok({"finale": _FINALE})
    _gone(page, _WIN)


def test_finale_slow_says_taking_longer_with_a_button(page, base):
    h = _finale_open(page, base)
    page.evaluate("() => { window.orwellRefreshFinale(); }")
    h.wait(page)
    _wait_state(page, "slow", _WIN)
    assert _line(page, _WIN)["retry"]


def test_finale_error_keeps_the_last_reveals_and_offers_retry(page, base):
    h = _finale_open(page, base)
    page.evaluate("() => { window.orwellRefreshFinale(); }")
    h.wait(page)
    h.abort()
    _wait_state(page, "error", _WIN)
    assert _line(page, _WIN)["role"] == "alert" and "finale" in _line(page, _WIN)["text"].lower()
    assert page.evaluate("() => getComputedStyle(document.getElementById('orwell-finale')).display") != "none"  # not hidden by the failure
    _click_retry(page, _WIN + " [data-op-retry]")
    h.wait(page)
    h.ok({"finale": _FINALE})
    _gone(page, _WIN)


# ── 6. memory wall ──────────────────────────────────────────────────────────
def _memory_open(pg, base):
    _app_stubs(pg)
    _open(pg, base, wait="window._orwellMemoryOpen")
    h = Held(pg, "**/api/orwell/knowledge*")
    pg.evaluate("() => window._orwellMemoryOpen()")
    h.wait(pg)
    return h


def test_memory_wall_normal_loading_line_then_gone(page, base):
    h = _memory_open(page, base)
    page.wait_for_selector(_WIN, timeout=3000)
    assert "Loading what you know" in _line(page, _WIN)["text"]
    h.ok({"started": True, "items": []})
    _gone(page, _WIN)


def test_memory_wall_slow_says_taking_longer_with_a_button(page, base):
    _memory_open(page, base)
    _wait_state(page, "slow", _WIN)
    assert _line(page, _WIN)["retry"]


def test_memory_wall_error_plain_with_retry(page, base):
    h = _memory_open(page, base)
    h.abort()
    _wait_state(page, "error", _WIN)
    assert _line(page, _WIN)["role"] == "alert" and "memory wall" in _line(page, _WIN)["text"]
    _click_retry(page, _WIN + " [data-op-retry]")
    h.wait(page)
    h.ok({"started": True, "items": []})
    _gone(page, _WIN)


# ── 7. new season and fast-forward ──────────────────────────────────────────
_NS = "#ons-msg .op-status"


def _season(pg, base, mode):
    _app_stubs(pg)
    _open(pg, base, wait="window._orwellNewSeasonShow")
    pg.evaluate("() => { window.styledConfirm = async () => true; }")
    pg.evaluate("(m) => window._orwellNewSeasonShow(m)", mode)
    pg.wait_for_selector("#ons-msg", state="attached", timeout=10000)


def _press(pg, mode):
    pg.evaluate("() => document.querySelector('%s').click()" % ("#ons-conclude" if mode == "evicted" else ".ons-btn[data-keep=\"1\"]"))


@pytest.mark.parametrize("mode,path,label", [("post-season", "**/api/orwell/next-season", "Bringing your houseguest back"),
                                              ("evicted", "**/api/orwell/conclude-season", "Playing out the rest of the season")])
def test_season_normal_line_within_300ms(page, base, mode, path, label):
    h = Held(page, path)
    _season(page, base, mode)
    t = _timed_line(page, "document.querySelector(a).click();", "#ons-msg .op-status",
                    "#ons-conclude" if mode == "evicted" else ".ons-btn[data-keep=\"1\"]")
    assert t["text"] and label in t["text"] and t["dt"] < 300


@pytest.mark.parametrize("mode,path", [("post-season", "**/api/orwell/next-season"), ("evicted", "**/api/orwell/conclude-season")])
def test_season_slow_says_taking_longer_with_a_button(page, base, mode, path):
    Held(page, path)
    _season(page, base, mode)
    _press(page, mode)
    _wait_state(page, "slow", _NS)
    ln = _line(page, _NS)
    assert "taking longer" in ln["text"].lower() and ln["retry"]


@pytest.mark.parametrize("mode,path", [("post-season", "**/api/orwell/next-season"), ("evicted", "**/api/orwell/conclude-season")])
def test_season_error_plain_with_retry_that_sends_again(page, base, mode, path):
    h = Held(page, path)
    _season(page, base, mode)
    _press(page, mode)
    h.wait(page)
    h.abort()
    _wait_state(page, "error", _NS)
    ln = _line(page, _NS)
    assert ln["role"] == "alert" and ln["retry"]
    _click_retry(page, _NS + " [data-op-retry]")
    h.wait(page)
    assert h.n == 2


# ── 8. session switch ───────────────────────────────────────────────────────
_SW = "#session-switch-progress .op-status"


def _switch_open(pg, base):
    _app_stubs(pg)
    _open(pg, base, wait="window.sessionModule && window.sessionModule.selectSession")
    return Held(pg, "**/api/history/zz-1204*")


def test_session_switch_normal_loading_line_within_300ms_then_gone(page, base):
    h = _switch_open(page, base)
    t = _timed_line(page, "window.sessionModule.selectSession('zz-1204');", "#session-switch-progress .op-status")
    assert t["text"] and "Loading this chat" in t["text"] and t["dt"] < 300
    h.wait(page)
    h.ok({"history": [], "model": None})
    _gone(page, _SW)


def test_session_switch_slow_says_taking_longer_with_a_button(page, base):
    h = _switch_open(page, base)
    page.evaluate("() => { window.sessionModule.selectSession('zz-1204'); }")
    h.wait(page)
    _wait_state(page, "slow", _SW)
    assert "taking longer" in _line(page, _SW)["text"].lower() and _line(page, _SW)["retry"]


def test_session_switch_error_plain_with_retry_that_loads_again(page, base):
    h = _switch_open(page, base)
    page.evaluate("() => { window.sessionModule.selectSession('zz-1204'); }")
    h.wait(page)
    h.abort()
    _wait_state(page, "error", _SW)
    assert _line(page, _SW)["role"] == "alert" and "load this chat" in _line(page, _SW)["text"]
    _click_retry(page, _SW + " [data-op-retry]")
    h.wait(page)
    h.ok({"history": [], "model": None})
    _gone(page, _SW)


# ── 9. ceremony Continue ────────────────────────────────────────────────────
_CER = "#orwell-decision-card .op-status"
_STEP = {"kind": "ceremony-step", "id": "veto-ceremony-2", "binding": False, "text": "The host reads the veto result aloud.",
         "ceremony": {"kind": "veto-ceremony", "step": 2, "of": 3, "stepId": "veto-ceremony-2"}}


def _ceremony(pg, base):
    _app_stubs(pg)
    pg.route("**/api/orwell/status", lambda r: r.fulfill(**_json({"pending": _STEP})))
    h = Held(pg, "**/api/orwell/ceremony-continue")
    _open(pg, base)
    pg.evaluate("(p) => window.dispatchEvent(new CustomEvent('orwell:pending', { detail: { pending: p } }))", _STEP)
    pg.wait_for_selector(".odec-watch button.odec-confirm", timeout=10000)
    return h


def test_ceremony_continue_normal_feedback_within_300ms_then_the_card_goes(page, base):
    h = _ceremony(page, base)
    t = page.evaluate("""() => { const t0 = performance.now(); document.querySelector('.odec-watch button.odec-confirm').click();
        const e = document.querySelector('.odec-watch .op-status'); return { dt: performance.now() - t0, text: e && e.textContent }; }""")
    assert t["text"] and "Moving the ceremony along" in t["text"] and t["dt"] < 300
    h.wait(page)
    h.ok({"beatSeq": 1, "pending": None})
    page.wait_for_function("() => !document.querySelector('.odec-watch')", timeout=6000)


def test_ceremony_continue_slow_says_taking_longer_with_a_button(page, base):
    _ceremony(page, base)
    page.evaluate("() => document.querySelector('.odec-watch button.odec-confirm').click()")
    _wait_state(page, "slow", ".odec-watch .op-status")
    assert "taking longer" in _line(page, ".odec-watch .op-status")["text"].lower()


def test_ceremony_continue_error_plain_with_retry_that_presses_again(page, base):
    h = _ceremony(page, base)
    page.evaluate("() => document.querySelector('.odec-watch button.odec-confirm').click()")
    h.wait(page)
    h.abort()
    _wait_state(page, "error", ".odec-watch .op-status")
    ln = _line(page, ".odec-watch .op-status")
    assert ln["role"] == "alert" and "Continue" in ln["text"] and ln["retry"]
    _click_retry(page, ".odec-watch .op-status [data-op-retry]")
    h.wait(page)
    h.ok({"beatSeq": 1, "pending": None})
    page.wait_for_function("() => !document.querySelector('.odec-watch')", timeout=6000)


# ── 10. casting to house cutover (kept as it was; only the slow limit is added) ─
def test_finalizing_card_is_unchanged_and_gains_a_slow_line_only_when_it_runs_long(page, base):
    _app_stubs(page)
    _open(page, base, wait="window._orwellFinalizing")
    page.evaluate("() => window._orwellFinalizing.begin()")
    assert "Production is finalizing your casting" in page.evaluate("() => document.getElementById('orwell-finalizing').textContent")
    assert page.evaluate("() => getComputedStyle(document.querySelector('#orwell-finalizing .op-status')).display") == "none"  # working: the card IS the line
    _wait_state(page, "slow", "#orwell-finalizing .op-status")
    assert page.evaluate("() => getComputedStyle(document.querySelector('#orwell-finalizing .op-status')).display") != "none"
    assert "taking longer" in _line(page, "#orwell-finalizing .op-status")["text"].lower()
    page.evaluate("() => window._orwellFinalizing.end()")
    assert page.query_selector("#orwell-finalizing") is None
