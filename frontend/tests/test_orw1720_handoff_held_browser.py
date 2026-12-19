"""ORW-1720 (browser gate): the casting hand-off turn keeps its bubbles through the settle, in every window and after reload.

The hand-off turn (ORW-1351) starts as a casting turn: its rounds before the finalize stream live, one bubble per round. createCharacter starts the season and arms the
hold; every round after it is held and delivered as ONE block. Before this change the row kept one round text per held round, so the end-of-run settle and every
reload painted the held move-in as several bubbles: the layout changed after the player had read it. Now the row stores the held part as delivered, and the casting
round before it as it streamed.

Real engine (no season yet) + real FE + the scripted stub + a real Chromium: the stub that ORW-1718's browser gate could not point at a casting finalize. The casting
interview's chat is opened and bound first (its opening turn gets the stub's generic reply); the player's turn then scripts three rounds: casting prose and a
createCharacter call (the real FE tool path starts the real season and arms the hold), move-in prose and a status call, and the closing move-in prose behind a gate.
Roles only; the reply text is a tag.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.request

import pytest

from test_m0_3_midgen_join import _boot_stack, _kick_turn_async, _post_form, _set_hold, _type_send, _wait_stub_took, _fresh_stub_script, STUB  # noqa: F401

pytestmark = pytest.mark.browser

_MSG = "I am ready to move in."


@pytest.fixture(scope="module")
def _cstack():
    for st in _boot_stack(create_game=False):
        _wait_feed(st["fe"])
        yield st


def _wait_feed(fbase):
    """The casting page opens the interview only once the model list shows a live model (orwellOnboarding.anyModelConfigured); the list fills from a background
    probe of the stub, so ask for a refresh until it does (no game is started here, unlike the shared stack)."""
    deadline = time.time() + 30
    while time.time() < deadline:
        d = json.loads(urllib.request.urlopen(fbase + "/api/models?refresh=true", timeout=10).read() or b"{}")
        if any(it.get("models") and not it.get("offline") for it in d.get("items") or []):
            return
        time.sleep(0.5)
    raise AssertionError("the stub model never showed in the model list")


def _norm(html):
    """The monogram avatar's SVG gradient id is a page-wide counter (`owm<n>`), so it differs between pages that rendered different numbers of bubbles."""
    return re.sub(r"owm\d+", "owm#", html or "")


_IDLE_JS = ("() => { const cm = window.chatModule, sm = window.sessionModule; const cur = sm && sm.getCurrentSessionId && sm.getCurrentSessionId();"
            " return !!cur && !(cm && cm.hasActiveStream && cm.hasActiveStream(cur)); }")

# Every AI bubble that carries the turn's tag, in transcript order: its text and its markup. The markup is serialized with each element's attributes in name order:
# a window that learned the player's name at the season start (`data-ow-names`) sets that attribute later than a fresh load does, which changes only the order.
_BUBBLES_JS = """(tag) => {
  const ser = (n) => {
    if (n.nodeType === 3) return n.nodeValue;
    if (n.nodeType !== 1) return '';
    const attrs = Array.from(n.attributes).map(a => a.name + '="' + a.value + '"').sort().join(' ');
    return '<' + n.localName + (attrs ? ' ' + attrs : '') + '>' + Array.from(n.childNodes).map(ser).join('') + '</' + n.localName + '>';
  };
  return Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).filter(e => (e.textContent || '').includes(tag))
    .map(e => ({ body: ((e.querySelector('.body') || e).textContent || '').trim(), html: ser(e), db: e.dataset.dbId || '', footer: !!e.querySelector('.msg-footer') }));
}"""


def _launch(pw):
    try:
        return pw.chromium.launch()
    except Exception as e:
        pytest.skip(f"chromium unavailable: {e}")


def _open(browser, fbase, session=None):
    page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
    page.goto(fbase + "/", wait_until="load", timeout=30000)
    if session:
        page.wait_for_function("(id) => window.sessionModule && window.sessionModule.getCurrentSessionId() === id", arg=session, timeout=30000)
    return page


def _canon(fbase):
    return json.loads(urllib.request.urlopen(fbase + "/api/orwell/game-session", timeout=10).read()).get("sessionId") or ""


def _bind_interview(stack):
    """The casting interview's chat, opened the way a first window opens it (a real FE chat row, its first casting turn answered with the stub's generic reply),
    but over the socket from the test: the server binds it as the game's session, so every page opened after converges on it and sends no opener of its own
    (a page that opens the interview itself races its own producers' opener against the test's turn)."""
    fbase = stack["fe"]
    sess = _post_form(fbase, "/api/session", {"name": "orw1720-casting", "model": "stub-narrator", "skip_validation": "true", "endpoint_id": stack["endpoint_id"]}).get("id")
    assert sess, "could not create the casting interview's chat"
    _kick_turn_async(fbase, "Hello, producers.", sess).join(timeout=120)
    deadline = time.time() + 15
    while time.time() < deadline and _canon(fbase) != sess:
        time.sleep(0.5)
    assert _canon(fbase) == sess, f"the casting interview's chat was not bound as the game's session: {_canon(fbase)!r}"
    return sess


def _settled(page, tag, last):
    page.wait_for_function("([t, l]) => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).some(x => (x.textContent || '').includes(l) && x.dataset.dbId"
                           " && x.querySelector('.msg-footer'))", arg=[tag, last], timeout=90000)
    page.wait_for_function(_IDLE_JS, timeout=30000)
    page.wait_for_timeout(1500)  # a late reconcile (the season start's state edge, the decision rail's refresh) lands inside this window
    out = page.evaluate(_BUBBLES_JS, tag)
    for b in out:
        b["html"] = _norm(b["html"])
    return out


def _script(tag, gate):
    """Three rounds of the hand-off turn. Two sentences per round: the loop passes a sentence on (into the hold, once armed) only when the next one has started.
    Each entry is taken only by its own round's request: the first by the player's line, the later ones by the round before them (the finalize purges the casting
    interview, the player's line with it, from the move-in rounds' context)."""
    STUB.script.append({"match": _MSG, "deltas": [f"{tag}-00 the producers nod. ", f"{tag}-01 you are cast. "], "delay": 0,
                        "tool_calls": [{"name": "createCharacter", "args": {"playerName": "P"}}]})
    STUB.script.append({"match": f"{tag}-01", "deltas": [f"{tag}-02 the doors swing open. ", f"{tag}-03 the hall is bright. "], "delay": 0,
                        "tool_calls": [{"name": "gameStatus", "args": {}}]})
    entry = {"match": f"{tag}-03", "deltas": [f"{tag}-04 everyone cheers. ", f"{tag}-05 a bag hits the floor."], "delay": 0, "gate": gate}
    STUB.script.append(entry)
    return entry


@pytest.mark.flaky(reruns=0)
def test_the_hand_off_turn_keeps_its_bubbles_in_every_window_and_after_reload(_cstack):
    from playwright.sync_api import sync_playwright

    fbase = _cstack["fe"]
    _set_hold(_cstack, True)
    gate = threading.Event()
    tag = "handoff"
    try:
        with sync_playwright() as pw:
            browser = _launch(pw)
            canon = _bind_interview(_cstack)
            a = _open(browser, fbase, canon)
            b = _open(browser, fbase, canon)  # a second window on the same interview, watching
            entry = _script(tag, gate)
            _type_send(a, _MSG)
            _wait_stub_took(entry)
            gate.set()
            sa = _settled(a, tag, f"{tag}-05")
            sb = _settled(b, tag, f"{tag}-05")
            fresh = _settled(_open(browser, fbase, canon), tag, f"{tag}-05")
            a.reload(wait_until="load", timeout=30000)
            a.wait_for_function("(id) => window.sessionModule && window.sessionModule.getCurrentSessionId() === id", arg=canon, timeout=30000)
            sr = _settled(a, tag, f"{tag}-05")
            browser.close()
    finally:
        gate.set()
    bodies = [[b["body"] for b in s] for s in (sa, sb, fresh, sr)]
    print("ORW-1720 bubbles:", json.dumps(bodies, indent=1))
    want = [[f"{tag}-00", f"{tag}-01"], [f"{tag}-02", f"{tag}-03", f"{tag}-04", f"{tag}-05"]]
    for st, who in ((sa, "sending window"), (sb, "second window"), (fresh, "fresh window"), (sr, "sending window after reload")):
        got = [[p for p in re.findall(re.escape(tag) + r"-\d\d", b["body"])] for b in st]
        assert got == want, f"{who}: the casting round as streamed, then the held move-in as ONE bubble; got {[b['body'] for b in st]!r}"
        assert all(b["db"] for b in st) and st[-1]["footer"], f"{who}: the reply was never finalized (a saved id on each bubble, the footer on the last): {st!r}"
    for st, who in ((sa, "sending window"), (sb, "second window"), (sr, "sending window after reload")):
        assert [b["html"] for b in st] == [b["html"] for b in fresh], (
            f"{who}: the bubbles differ from what a fresh load renders:\n{who}: {[b['html'] for b in st]}\nfresh: {[b['html'] for b in fresh]}")
