"""ORW-275 (Lane B half): week chapters. The pure chapter logic (Node) + the chapter bar and re-render in a real browser against the live stack, with /api/history faked so
the transcript spans two game weeks. Roles only; no model."""
import json
import os
import shutil
import subprocess
import time

import pytest

from _settle import app_ready

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "js")


def _node(program):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    mod = os.path.join(STATIC, "orwellChapters.js").replace("\\", "/")
    p = subprocess.run([node, "--input-type=module", "-e", f"import * as c from 'file://{mod}';\n{program}"], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def _row(role, text, **md):
    return {"role": role, "content": text, "metadata": md}


HIST = [
    _row("assistant", "casting talk"),                                   # no week: inherits the first chapter
    _row("assistant", "w1 a", game_moment="Week 1 · Premiere · Evening"),
    _row("user", "w1 b", game_moment="Week 1 · Nominations · Morning"),
    _row("assistant", "w2 a", week=2),
    _row("user", "w2 b", game_moment="Week 2 · Veto competition · Evening"),
    _row("assistant", "w2 stray", game_moment="Week 1 · stale stamp"),   # a stray older stamp can never reopen an older chapter
]


def test_chapter_of_message_prefers_the_numeric_week_then_the_game_moment():
    out = _node(f"const r={json.dumps(HIST)};process.stdout.write(JSON.stringify(r.map(c.chapterOfMessage)));")
    assert out == [None, 1, 1, 2, 2, 1]


def test_index_fills_gaps_forward_and_never_goes_backwards():
    out = _node(f"const i=c.chapterIndex({json.dumps(HIST)});process.stdout.write(JSON.stringify(i));")
    assert out["weeks"] == [1, 2] and out["current"] == 2
    assert out["rowWeek"] == [1, 1, 1, 2, 2, 2]


def test_slice_for_view_current_and_past_and_inactive():
    out = _node(f"""const h={json.dumps(HIST)};
const t=(v)=>c.sliceForView(h,v).map(m=>m.content);
process.stdout.write(JSON.stringify({{cur:t('current'),w1:t(1),bad:t(9),one:c.sliceForView(h.slice(0,3),'current').length,same:c.sliceForView(h.slice(0,3),'current')===undefined}}));""")
    assert out["cur"] == ["w2 a", "w2 b", "w2 stray"]
    assert out["w1"] == ["casting talk", "w1 a", "w1 b"]
    assert out["bad"] == out["cur"]            # an unknown week falls back to the current one
    assert out["one"] == 3                    # fewer than two weeks: untouched


def test_rows_for_returns_the_same_array_when_chapters_are_not_active():
    out = _node("const h=[{role:'user',content:'x',metadata:{game_moment:'Week 1 · A'}}];process.stdout.write(JSON.stringify(c.rowsFor('s',h)===h));")
    assert out is True


def test_rows_for_filters_to_the_view_of_that_session():
    out = _node(f"""const h={json.dumps(HIST)};
const a=c.rowsFor('s1',h).map(m=>m.content);
c.setView('s1',1);
const b=c.rowsFor('s1',h).map(m=>m.content);
const o=c.rowsFor('s2',h).map(m=>m.content);
c.setView('s1','current');
process.stdout.write(JSON.stringify({{a,b,o,view:c.getView('s1')}}));""")
    assert out["a"] == ["w2 a", "w2 b", "w2 stray"] and out["b"] == ["casting talk", "w1 a", "w1 b"]
    assert out["o"] == out["a"] and out["view"] == "current"


def test_the_goodnight_row_saved_after_the_chapter_row_stays_in_the_week_it_closes():
    # storage order on an eviction night: ...week 1 rows, the week-chapter row (week 2), the narrator's goodnight (stamped week 1), then week 2 rows
    h = [_row("assistant", "w1 a", week=1),
         _row("assistant", "Week 2. Out: X.", kind="week-chapter", week=2, recap={"evicted": ["X"], "hoh": None, "standing": "You are still in the game. 5 houseguests remain."}),
         _row("assistant", "goodnight", week=1),
         _row("user", "w2 a", week=2),
         _row("assistant", "w2 unstamped")]
    out = _node(f"const h={json.dumps(h)};const i=c.chapterIndex(h);process.stdout.write(JSON.stringify({{rw:i.rowWeek,w1:c.sliceForView(h,1).map(m=>m.content),cur:c.sliceForView(h,'current').map(m=>m.content)}}));")
    assert out["rw"] == [1, 2, 1, 2, 2]
    assert out["w1"] == ["w1 a", "goodnight"]
    assert out["cur"] == ["Week 2. Out: X.", "w2 a", "w2 unstamped"]


def test_the_recap_card_is_escaped_and_leaves_out_empty_parts():
    out = _node("""process.stdout.write(JSON.stringify([
      c.weekChapterCardHtml({week: 3, recap: {evicted: ['A <b>', 'B'], hoh: null, standing: 'You are on the block.'}}, (x) => String(x).replace(/</g,'&lt;')),
      c.weekChapterCardHtml({week: 4, recap: {evicted: [], hoh: null, standing: ''}}, (x) => String(x))]));""")
    assert "Week 3" in out[0] and "A &lt;b>, B" in out[0] and "You are on the block." in out[0] and "Head of Household" not in out[0]
    assert "Out:" not in out[1] and "Week 4" in out[1]


# ── a real browser against the live stack, /api/history faked to span two weeks ──────────────────────

from test_m0_3_midgen_join import STUB, _stack  # noqa: E402,F401
from test_p0h_day1_clock_e2e import _session  # noqa: E402

pytestmark_browser = pytest.mark.browser


def _game_chat(stack, name):
    """The chat a test drives. ORW-375 ROOT CAUSE (reproduced, sequence logged): the first chat created in the shared stack becomes the CANONICAL game session (ADR 0008/0012), and
    the page force-selects it - over the hash and over whatever the test just selected - every time `loadSessions` runs (boot, any refresh). A test that drove a LATER, non-canonical
    chat was therefore repainted by the canonical chat's own current week at an arbitrary moment (bar "Week 2 / Past weeks", rows of week 2, the live guard silent, setView never
    called for the displayed chat) - or timed out waiting for its chat to be the current one. A real player has exactly one game chat, so this is a test-isolation race, not a product
    bug. Drive the bound chat when there is one (the mocked /api/history answers for any id), else the one just created."""
    import urllib.request
    sid = _session(stack, name)
    bound = None
    for _ in range(5):  # a transient failure must not silently pick a non-canonical chat (that is the race this helper removes)
        try:
            bound = json.loads(urllib.request.urlopen(stack["fe"] + "/api/orwell/game-session", timeout=10).read()).get("sessionId")
            break
        except Exception:  # noqa: BLE001
            time.sleep(0.5)
    else:
        raise AssertionError("/api/orwell/game-session never answered; refusing to drive a non-canonical chat")
    return bound or sid


def _select(page, sid):
    """Open a chat the way the sidebar does, without awaiting selectSession's promise in page.evaluate and without starting a redundant selection.
    What is verified: under CI load an awaited `selectSession` promise did not settle in these tests (they mock /api/history with page.route), so the promise is held on
    window and a flag is waited on instead; and the page's own boot selection usually opens this same chat already, so a second un-awaited selectSession can repaint the
    current week after the test picked a past week. ORW-375 ROOT CAUSE (reproduced): the tests now open the page at `/#<sid>` (the hash wins the boot ladder), because without it the page's own boot/refresh selection (`loadSessions`: canonical > hash > current > saved > most-recent, here a DIFFERENT chat once an earlier test in the file has created one) lands AFTER the test's selectSession and repaints that other chat's current week over the picked past week (bar "Week 2 / Past weeks", guard silent, no setView): a test-isolation race, not a product bug (a real player has one game chat).
    So: select only when the page is not already on this chat, then wait until the chat has stopped changing (`_settled`)."""
    page.wait_for_function("() => !!(window.sessionModule && window.sessionModule.getCurrentSessionId)", timeout=15000)
    # When we DO select, the promise is held on window (so it can never be collected) and we wait for it to settle via a flag, never by awaiting it here.
    page.evaluate("""(id) => { const sm = window.sessionModule; window.__selDone = true;
      if (sm.getCurrentSessionId() !== id) { window.__selDone = false; window.__selP = Promise.resolve(sm.selectSession(id)).finally(() => { window.__selDone = true; }); } }""", sid)
    page.wait_for_function("(id) => window.__selDone === true && window.sessionModule.getCurrentSessionId() === id", arg=sid, timeout=15000)


def _settled(page, quiet_ms=800, timeout=15000):
    """Wait until #chat-history has had no DOM change for `quiet_ms` (every in-flight paint has landed)."""
    page.evaluate("""() => { if (window.__chMo) return; const box = document.getElementById('chat-history'); window.__chLast = performance.now();
      window.__chMo = new MutationObserver(() => { window.__chLast = performance.now(); }); window.__chMo.observe(box, {childList: true, subtree: true}); }""")
    page.wait_for_function("(q) => performance.now() - window.__chLast > q", arg=quiet_ms, timeout=timeout)


@pytest.mark.browser
def test_the_bar_shows_the_current_week_and_a_past_week_is_one_tap_away(_stack):  # noqa: F811
    from playwright.sync_api import sync_playwright
    sid = _game_chat(_stack, "ch275")
    hist = [dict(m, id=f"id{i}", seq=i + 1) for i, m in enumerate(HIST)]
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"chromium unavailable: {e}")
        page = browser.new_context().new_page()
        page.route("**/api/history/**", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"history": hist, "model": "stub-narrator"})))
        page.goto(_stack["fe"] + "/#" + sid, wait_until="load")  # ORW-375: open THIS chat at boot (see _select)
        app_ready(page, names=("chatModule", "sessionModule"))
        _select(page, sid)
        page.wait_for_selector("#orwell-chapter-bar", timeout=15000)
        txt = lambda: page.evaluate("() => Array.from(document.querySelectorAll('#chat-history .msg')).map(e => e.textContent.replace(/\\s+/g,' ').trim())")  # noqa: E731
        page.wait_for_function("() => document.querySelectorAll('#chat-history .msg').length >= 3", timeout=15000)
        _settled(page)
        cur = txt()
        assert any("w2 a" in t for t in cur) and not any("w1 a" in t for t in cur), cur
        assert "Week 2" in page.inner_text("#orwell-chapter-bar")
        page.select_option("#orwell-chapter-bar select", "1")
        page.wait_for_function("() => (document.getElementById('orwell-chapter-bar') || {}).textContent.includes('Reading Week 1')", timeout=15000)
        page.wait_for_function("() => document.querySelector('#chat-history').textContent.includes('w1 a')", timeout=15000)
        _settled(page)
        past = txt()
        assert any("w1 a" in t for t in past) and not any("w2 a" in t for t in past), past
        assert "Reading Week 1" in page.inner_text("#orwell-chapter-bar")
        page.click("#orwell-chapter-bar button[data-action=current]")
        page.wait_for_function("() => document.querySelector('#chat-history').textContent.includes('w2 a')", timeout=15000)
        browser.close()


@pytest.mark.browser
def test_a_week_picked_while_the_chat_reloads_is_the_week_that_stays(_stack):  # noqa: F811
    """ORW-293 (main red at d1dbc361): selectSession chose the week's rows when the history ARRIVED, then waited out a 120 ms fade before painting them. A week
    picked inside that fade was painted over by the rows chosen before the pick (Week 2 drawn back over Week 1). Forced deterministically here: reopen the chat,
    wait until the fade has started (the history is in hand), pick Week 1, and after everything settles Week 1 must be what is shown."""
    from playwright.sync_api import sync_playwright
    sid = _game_chat(_stack, "ch275-race")
    hist = [dict(m, id=f"rid{i}", seq=i + 1) for i, m in enumerate(HIST)]
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"chromium unavailable: {e}")
        page = browser.new_context().new_page()
        page.route("**/api/history/**", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"history": hist, "model": "stub-narrator"})))
        page.goto(_stack["fe"] + "/#" + sid, wait_until="load")  # ORW-375: open THIS chat at boot (see _select)
        _select(page, sid)
        page.wait_for_selector("#orwell-chapter-bar select", timeout=15000)
        page.wait_for_function("() => document.querySelector('#chat-history').textContent.includes('w2 a')", timeout=15000)
        _settled(page)
        # The pick is armed and the reload started in ONE evaluate (a MutationObserver fires in the same task that sets the fade's opacity:0, so the pick can neither miss the 120 ms
        # fade nor land outside it, whatever the CPU load - a rAF poll started after a Python round trip did, ORW-375).
        page.evaluate("""(id) => { window.__raceDone = false; window.__pickedInFade = false;
          const box = document.getElementById('chat-history');
          const mo = new MutationObserver(() => { if (box.style.opacity === '0' && !window.__pickedInFade) { mo.disconnect();
            const sel = document.querySelector('#orwell-chapter-bar select'); sel.value = '1'; sel.dispatchEvent(new Event('change', {bubbles: true})); window.__pickedInFade = true; } });
          mo.observe(box, {attributes: true, attributeFilter: ['style']});
          window.__raceP = Promise.resolve(window.sessionModule.selectSession(id)).finally(() => { window.__raceDone = true; }); }""", sid)
        page.wait_for_function("() => window.__pickedInFade === true", timeout=15000)
        assert page.evaluate("() => window.__pickedInFade === true")
        page.wait_for_function("() => window.__raceDone === true", timeout=15000)
        _settled(page)
        rows = page.evaluate("() => Array.from(document.querySelectorAll('#chat-history .msg')).map(e => e.textContent.replace(/\\s+/g,' ').trim())")
        bar = page.inner_text("#orwell-chapter-bar")
        trig = page.evaluate("() => window.__guardTrigger || null")
        browser.close()
    assert "Reading Week 1" in bar, (bar, trig)
    assert any("w1 a" in t for t in rows) and not any("w2 a" in t for t in rows), (rows, trig)


@pytest.mark.browser
def test_the_boundary_row_renders_as_a_recap_card_with_no_footer_actions(_stack):  # noqa: F811
    from playwright.sync_api import sync_playwright
    sid = _game_chat(_stack, "ch275b")
    h = [_row("assistant", "w1 a", week=1),
         _row("assistant", "Week 2. Out: X.", kind="week-chapter", week=2, recap={"evicted": ["Xavier"], "hoh": None, "standing": "You are still in the game. 5 houseguests remain."}),
         _row("assistant", "goodnight", week=1),
         _row("user", "w2 hello", week=2)]
    hist = [dict(m, id=f"id{i}", seq=i + 1) for i, m in enumerate(h)]
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"chromium unavailable: {e}")
        page = browser.new_context().new_page()
        page.route("**/api/history/**", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"history": hist, "model": "stub-narrator"})))
        page.goto(_stack["fe"] + "/#" + sid, wait_until="load")  # ORW-375: open THIS chat at boot (see _select)
        app_ready(page, names=("chatModule", "sessionModule"))
        _select(page, sid)
        page.wait_for_selector("#orwell-chapter-bar", timeout=15000)
        page.wait_for_selector(".ow-week-card", timeout=15000)
        card = page.inner_text(".ow-week-card")
        assert "Week 2" in card and "Xavier" in card and "5 houseguests remain" in card, card
        assert page.evaluate("() => { const m = document.querySelector('.msg[data-kind=week-chapter]'); return !!m && (!m.querySelector('.msg-footer') || getComputedStyle(m.querySelector('.msg-footer')).display === 'none'); }")
        body = page.inner_text("#chat-history")
        assert "w2 hello" in body and "goodnight" not in body and "w1 a" not in body  # the closing week's goodnight is in the past chapter
        browser.close()


# ── ORW-714: a new season in the SAME chat must not hide its own replies behind the old season's later week ─────────
# A game reset keeps the chat sessions, so the old season's rows (up to its Week 2) stay above the new casting interview. The new season's narrator replies are stamped with the
# numeric week 1, which the running maximum of the old season (2) filed under a past chapter: the bar read "Week 2", the player's own lines (no stamp) stayed visible and every
# narrator reply vanished, even after a reload.
SEASON_RESTART = [
    _row("assistant", "old w1", week=1),
    _row("user", "old w2 q", week=2),
    _row("assistant", "old w2 a", week=2),
    _row("user", "cast hello", phase="casting"),
    _row("assistant", "cast question", phase="casting"),
    _row("user", "new first line"),
    _row("assistant", "new narrator reply", week=1, game_moment="Week 1 · Premiere · Evening"),
]


def test_orw714_a_new_season_in_the_same_chat_shows_its_own_rows_only():
    out = _node(f"const h={json.dumps(SEASON_RESTART)};const v=c.rowsFor('s714',h).map(m=>m.content);process.stdout.write(JSON.stringify({{v,w:c.chapterIndex(h.slice(c.seasonStart(h))).weeks}}));")
    assert out["v"] == ["cast hello", "cast question", "new first line", "new narrator reply"]
    assert out["w"] == [1]


def test_orw714_one_season_with_a_casting_prefix_is_untouched():
    h = [_row("user", "cast hello", phase="casting"), _row("assistant", "cast q", phase="casting"), _row("assistant", "w1", week=1), _row("assistant", "w2", week=2)]
    out = _node(f"const h={json.dumps(h)};process.stdout.write(JSON.stringify(c.rowsFor('s714b',h).map(m=>m.content)));")
    assert out == ["w2"]


@pytest.mark.browser
def test_orw714_the_first_narrator_reply_of_a_new_season_is_visible_and_survives_a_reload(_stack):  # noqa: F811
    from playwright.sync_api import sync_playwright
    sid = _game_chat(_stack, "ch714")
    hist = [dict(m, id=f"sid{i}", seq=i + 1) for i, m in enumerate(SEASON_RESTART)]
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"chromium unavailable: {e}")
        page = browser.new_context().new_page()
        page.route("**/api/history/**", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"history": hist, "model": "stub-narrator"})))
        page.goto(_stack["fe"] + "/#" + sid, wait_until="load")
        app_ready(page, names=("chatModule", "sessionModule"))
        _select(page, sid)
        page.wait_for_function("() => document.querySelector('#chat-history').textContent.includes('new first line')", timeout=15000)
        _settled(page)
        assert "new narrator reply" in page.inner_text("#chat-history")
        assert "old w2 a" not in page.inner_text("#chat-history")
        page.reload(wait_until="load")
        app_ready(page, names=("chatModule", "sessionModule"))
        _select(page, sid)
        page.wait_for_function("() => document.querySelector('#chat-history').textContent.includes('new first line')", timeout=15000)
        _settled(page)
        assert "new narrator reply" in page.inner_text("#chat-history")
        browser.close()


# ── ORW-161: the anchored history window ──────────────────────────────────────────────────────────────────────────
def _seq_rows(n):
    return [{"role": "assistant" if i % 2 else "user", "content": f"m{i}", "seq": i + 1, "metadata": {}} for i in range(n)]


def test_orw161_a_short_transcript_is_untouched_and_a_long_one_keeps_the_newest_rows():
    out = _node(f"""const s={json.dumps(_seq_rows(80))}, l={json.dumps(_seq_rows(200))};
const a=c.windowOver(s,null), b=c.windowOver(l,null);
process.stdout.write(JSON.stringify({{shortSame:a.rows===s,shortHidden:a.hidden,n:b.rows.length,hidden:b.hidden,first:b.rows[0].content,last:b.rows[b.rows.length-1].content,anchor:b.anchor}}));""")
    assert out["shortSame"] is True and out["shortHidden"] == 0
    assert out["n"] == 50 and out["hidden"] == 150 and out["first"] == "m150" and out["last"] == "m199" and out["anchor"] == 151


def test_orw161_the_window_is_anchored_so_new_messages_append_without_dropping_the_oldest():
    out = _node(f"""const l={json.dumps(_seq_rows(200))};
const first=c.windowOver(l,null);
const grown=l.concat([{{role:'user',content:'new',seq:201,metadata:{{}}}}]);
const again=c.windowOver(grown,first.anchor);
process.stdout.write(JSON.stringify({{n:again.rows.length,first:again.rows[0].content,last:again.rows[again.rows.length-1].content,hidden:again.hidden}}));""")
    assert out == {"n": 51, "first": "m150", "last": "new", "hidden": 150}


def test_orw161_rows_without_a_seq_are_never_windowed():
    out = _node(f"""const l={json.dumps([{"role": "user", "content": str(i), "metadata": {}} for i in range(200)])};
const w=c.windowOver(l,null);process.stdout.write(JSON.stringify({{same:w.rows===l,hidden:w.hidden}}));""")
    assert out == {"same": True, "hidden": 0}


def test_orw161_rows_for_windows_a_long_chat_and_reveals_older_rows_on_demand():
    out = _node(f"""const l={json.dumps(_seq_rows(200))};
const a=c.rowsFor('sess',l).length;
c.showEarlier('sess','sess|all',l,151);
const b=c.rowsFor('sess',l).length;
c.showEarlier('sess','sess|all',l,91);
const d=c.rowsFor('sess',l).length;
c.showEarlier('sess','sess|all',l,31);
const e=c.rowsFor('sess',l);
process.stdout.write(JSON.stringify({{a,b,d,eSame:e===l,eLen:e.length}}));""")
    assert out == {"a": 50, "b": 110, "d": 170, "eSame": True, "eLen": 200}


@pytest.mark.browser
def test_orw161_a_long_chat_renders_its_newest_rows_and_reveals_earlier_ones_on_tap(_stack):  # noqa: F811
    from playwright.sync_api import sync_playwright
    sid = _game_chat(_stack, "ch161")
    hist = [dict(_row("assistant" if i % 2 else "user", f"line{i:03d}"), id=f"id{i}", seq=i + 1) for i in range(200)]
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"chromium unavailable: {e}")
        page = browser.new_context().new_page()
        page.route("**/api/history/**", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"history": hist, "model": "stub-narrator"})))
        page.goto(_stack["fe"] + "/#" + sid, wait_until="load")  # ORW-375: open THIS chat at boot (see _select)
        app_ready(page, names=("chatModule", "sessionModule"))
        _select(page, sid)
        page.wait_for_selector("#orwell-history-more", timeout=15000)
        count = lambda: page.evaluate("() => document.querySelectorAll('#chat-history .msg[data-from-history]').length")  # noqa: E731
        page.wait_for_function("() => document.querySelectorAll('#chat-history .msg').length >= 50", timeout=15000)
        assert count() == 50
        body = page.inner_text("#chat-history")
        assert "line199" in body and "line150" in body and "line149" not in body
        assert "(150)" in page.inner_text("#orwell-history-more")
        page.click("#orwell-history-more")
        page.wait_for_function("() => document.querySelectorAll('#chat-history .msg').length >= 110", timeout=15000)
        assert count() == 110 and "line090" in page.inner_text("#chat-history")
        browser.close()


def test_orw1748_the_players_own_message_that_crosses_a_week_boundary_stays_visible():
    # storage order of a turn that crosses the boundary: the player's row is saved FIRST (unstamped), then the turn-in saves the week-chapter row, then the reply (stamped with the new week)
    h = [_row("assistant", "w1 a", week=1),
         _row("user", "my last words of the week"),
         _row("assistant", "Week 2. Out: X.", kind="week-chapter", week=2, recap={"evicted": ["X"], "hoh": None, "standing": ""}),
         _row("assistant", "w2 reply", week=2)]
    out = _node(f"const h={json.dumps(h)};process.stdout.write(JSON.stringify({{cur:c.sliceForView(h,'current').map(m=>m.content),w1:c.sliceForView(h,1).map(m=>m.content),rows:c.rowsFor('s1748',h).map(m=>m.content)}}));")
    assert out["cur"] == ["my last words of the week", "Week 2. Out: X.", "w2 reply"]
    assert out["rows"] == out["cur"]            # the chat the player is looking at shows their own send
    assert out["w1"] == ["w1 a"]


def test_orw1748_a_user_row_with_no_boundary_after_it_keeps_its_week():
    h = [_row("assistant", "w1 a", week=1),
         _row("user", "mid week"),
         _row("assistant", "w1 reply", week=1),
         _row("assistant", "Week 2. Out: X.", kind="week-chapter", week=2, recap={}),
         _row("user", "w2 a"),
         _row("assistant", "w2 reply", week=2)]
    out = _node(f"const h={json.dumps(h)};process.stdout.write(JSON.stringify(c.chapterIndex(h).rowWeek));")
    assert out == [1, 1, 1, 2, 2, 2]
