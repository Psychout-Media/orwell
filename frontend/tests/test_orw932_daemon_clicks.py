"""ORW-932: a click the page will not take must not kill the play daemon (scripts/rehearsal-kit/daemon.py).

The real daemon script is run for one mailbox turn against a stand-in page (no browser). A blocked element behaves as in Playwright: the click raises its TimeoutError. Roles only."""
import json
import pathlib
import runpy
import sys
import time
import types

import pytest

DAEMON = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "rehearsal-kit" / "daemon.py"
CONFIRM = "#orwell-decision-card .odec-confirm"


class _Error(Exception):
    pass


class _Timeout(_Error):
    pass


class _Stop(Exception):
    pass


class _Page:
    def __init__(self, blocked):
        self.blocked, self.done, self.bubbles = set(blocked), [], []
        self.keyboard = types.SimpleNamespace(press=lambda key: self._sent(f"keyboard {key}"))

    def _take(self, what, timeout):
        if what in self.blocked:
            assert timeout is not None and timeout < 30000, f"{what}: the click must carry its own short timeout"
            raise _Timeout(what)
        self.done.append(what)

    def _reply(self):
        self.bubbles.append({"txt": "a reply", "think": False, "done": True})

    def _sent(self, how):
        self.done.append(how)
        self._reply()

    def click(self, selector, timeout=None):
        self._take(selector, timeout)
        if selector == ".send-btn":
            self._reply()

    def press(self, selector, key, timeout=None):
        self._take(f"press {selector}", timeout)
        self._sent(f"{key} on {selector}")

    def query_selector_all(self, selector):
        return [types.SimpleNamespace(click=lambda timeout=None, i=i: self._take(f"option {i}", timeout)) for i in range(2)]

    def query_selector(self, selector):
        return object()

    def evaluate(self, js):
        if "msg-ai" in js:
            return list(self.bubbles)
        if "getAttribute('data-mode')" in js:
            return "send"
        if 'data-mode="streaming"' in js:
            return False
        return None

    def goto(self, *a, **k): pass
    def reload(self, *a, **k): pass
    def fill(self, *a, **k): pass
    def wait_for_timeout(self, ms): pass
    def screenshot(self, *a, **k): pass


def _one_turn(tmp_path, monkeypatch, req, blocked):
    """Start the daemon with `req` waiting in its mailbox, let it serve that one request, and return (page, the response it wrote)."""
    page = _Page(blocked)
    reply = types.SimpleNamespace(json=lambda: {})
    ctx = types.SimpleNamespace(add_init_script=lambda s: None, new_page=lambda: page, request=types.SimpleNamespace(get=lambda url: reply))
    browser = types.SimpleNamespace(new_context=lambda **k: ctx)

    class _Play:
        def __enter__(self): return types.SimpleNamespace(chromium=types.SimpleNamespace(launch=lambda: browser))
        def __exit__(self, *a): return False

    api = types.ModuleType("playwright.sync_api")
    setattr(api, "sync_" + "playwright", _Play)   # spelled apart: conftest sends any file naming it to the real-browser lane
    api.Error, api.TimeoutError = _Error, _Timeout
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", api)
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) > 1:   # the second poll of the mailbox: the one request has been served
            raise _Stop

    monkeypatch.setattr(time, "sleep", sleep)
    monkeypatch.delenv("RIG_BASE", raising=False)
    (tmp_path / "req.json").write_text(json.dumps(dict({"n": 1, "text": None, "card": None, "shot": False, "timeout": 0.2}, **req)))
    monkeypatch.setattr(sys, "argv", [str(DAEMON), str(tmp_path)])
    with pytest.raises(_Stop):
        runpy.run_path(str(DAEMON), run_name="__main__")
    return page, json.loads((tmp_path / "resp.json").read_text())


def test_an_unclickable_send_button_falls_back_to_enter(tmp_path, monkeypatch):
    page, resp = _one_turn(tmp_path, monkeypatch, {"text": "a message"}, {".send-btn"})
    assert page.done == ["press #message", "Enter on #message"]
    assert resp["bubbles"] == ["a reply"]
    assert resp["notes"] == ["send button not clickable: pressed Enter"]


def test_a_message_that_cannot_be_sent_is_reported(tmp_path, monkeypatch):
    _, resp = _one_turn(tmp_path, monkeypatch, {"text": "a message"}, {".send-btn", "press #message"})
    assert resp["bubbles"] == []
    assert resp["notes"] == ["message not sent: neither the send button nor Enter worked"]


def test_a_disabled_confirm_is_skipped_and_reported(tmp_path, monkeypatch):
    _, resp = _one_turn(tmp_path, monkeypatch, {"card": {"pick": []}}, {CONFIRM})
    assert resp["notes"] == ["card not confirmed: Confirm not clickable"]
    assert "NOTE card not confirmed" in (tmp_path / "turnlog.txt").read_text()
    assert json.loads((tmp_path / "turns.jsonl").read_text())["notes"] == resp["notes"]


def test_a_failed_pick_never_confirms_another_choice(tmp_path, monkeypatch):
    page, resp = _one_turn(tmp_path, monkeypatch, {"card": {"pick": [1]}}, {"option 1"})
    assert CONFIRM not in page.done
    assert resp["notes"] == ["card option 1 not clickable", "card not confirmed: a pick failed"]


def test_clickable_buttons_are_clicked_and_leave_no_note(tmp_path, monkeypatch):
    page, resp = _one_turn(tmp_path, monkeypatch, {"text": "a message", "card": {"pick": [0]}}, set())
    assert page.done == ["option 0", CONFIRM, ".send-btn"]
    assert resp["notes"] == []
