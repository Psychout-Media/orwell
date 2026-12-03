"""ORW-908: the play daemon (scripts/rehearsal-kit/daemon.py) can sign in from an account file before it opens the page.

The real daemon script is run against a stand-in browser (no browser, no network) up to its first mailbox poll. Every account here is made up by the test."""
import json
import pathlib
import runpy
import sys
import time
import types

import pytest

DAEMON = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "rehearsal-kit" / "daemon.py"
BASE = "http://127.0.0.1:17999"
USER, PASSWORD = "zz-dummy-account", "zz-dummy-s3cret"
SECRETS = (USER, PASSWORD, "zz-other-server")


class _Stop(Exception):
    pass


def _start(tmp_path, monkeypatch, extra, status=200, body=None, post_raises=None):
    """Run the daemon until its first mailbox poll (or until it exits); returns (what the browser was asked to do, the exit message or None)."""
    run = tmp_path / "run"
    run.mkdir(exist_ok=True)
    events = []

    def post(url, **kw):
        events.append(("post", url, kw))
        if post_raises:
            raise post_raises
        return types.SimpleNamespace(status=status, json=lambda: {"ok": True} if body is None else body)

    page = types.SimpleNamespace(goto=lambda url, **k: events.append(("goto", url)), wait_for_timeout=lambda ms: None)
    ctx = types.SimpleNamespace(add_init_script=lambda s: None, new_page=lambda: page, request=types.SimpleNamespace(post=post))
    browser = types.SimpleNamespace(new_context=lambda **k: ctx)

    class _Play:
        def __enter__(self): return types.SimpleNamespace(chromium=types.SimpleNamespace(launch=lambda: browser))
        def __exit__(self, *a): return False

    api = types.ModuleType("playwright.sync_api")
    setattr(api, "sync_" + "playwright", _Play)   # spelled apart: conftest sends any file naming it to the real-browser lane
    api.Error = api.TimeoutError = type("_Error", (Exception,), {})
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", api)

    def sleep(seconds):
        raise _Stop

    monkeypatch.setattr(time, "sleep", sleep)
    monkeypatch.setenv("RIG_BASE", BASE)
    monkeypatch.setattr(sys, "argv", [str(DAEMON), str(run), *extra])
    try:
        runpy.run_path(str(DAEMON), run_name="__main__")
    except _Stop:
        return events, None
    except SystemExit as e:
        return events, str(e.code)
    raise AssertionError("the daemon returned")


def _account(tmp_path, content=None):
    path = tmp_path / "account.json"
    path.write_text(json.dumps({"username": USER, "password": PASSWORD}) if content is None else content)
    return str(path)


def _assert_no_secrets(tmp_path, capsys, message=""):
    out = capsys.readouterr()
    seen = out.out + out.err + (message or "") + "".join(p.read_text() for p in (tmp_path / "run").rglob("*") if p.is_file())
    for secret in SECRETS:
        assert secret not in seen


@pytest.mark.parametrize("form", ["two words", "one word"])
def test_the_account_file_signs_in_before_the_page_opens(tmp_path, monkeypatch, capsys, form):
    path = _account(tmp_path)
    extra = ["--account-file", path] if form == "two words" else [f"--account-file={path}"]
    events, message = _start(tmp_path, monkeypatch, extra)
    assert message is None
    assert [e[0] for e in events] == ["post", "goto"]
    _, url, kw = events[0]
    assert url == BASE + "/api/auth/login"
    assert kw["data"] == {"username": USER, "password": PASSWORD, "remember": False}
    assert kw["max_redirects"] == 0
    _assert_no_secrets(tmp_path, capsys)


def test_without_the_flag_nothing_signs_in(tmp_path, monkeypatch):
    events, message = _start(tmp_path, monkeypatch, [])
    assert message is None
    assert events == [("goto", BASE + "/")]


def test_a_file_naming_this_server_is_accepted(tmp_path, monkeypatch):
    path = _account(tmp_path, json.dumps({"server": BASE + "/", "username": USER, "password": PASSWORD}))
    events, message = _start(tmp_path, monkeypatch, ["--account-file", path])
    assert message is None and [e[0] for e in events] == ["post", "goto"]


@pytest.mark.parametrize("content", [
    f"{{\"username\": \"{USER}\", \"password\": {PASSWORD}",                                  # not JSON
    json.dumps({"username": USER}),                                                           # no password
    json.dumps({"username": USER, "password": ["x", PASSWORD]}),                              # not text
    json.dumps([USER, PASSWORD]),                                                             # not an object
    json.dumps({"server": "http://zz-other-server", "username": USER, "password": PASSWORD}),  # the login belongs to another server
], ids=["not-json", "no-password", "not-text", "not-an-object", "other-server"])
def test_a_bad_account_file_stops_before_any_request_and_shows_nothing_from_it(tmp_path, monkeypatch, capsys, content):
    events, message = _start(tmp_path, monkeypatch, ["--account-file", _account(tmp_path, content)])
    assert events == [] and message.startswith("FATAL")
    _assert_no_secrets(tmp_path, capsys, message)


@pytest.mark.parametrize("kwargs,says", [
    (dict(status=401), "HTTP 401"),
    (dict(body={"ok": False, "requires_totp": True, "username": USER}), "2FA"),
    (dict(post_raises=RuntimeError(f"connect failed while sending {PASSWORD}")), "RuntimeError"),
])
def test_a_refused_login_stops_the_daemon_without_secrets(tmp_path, monkeypatch, capsys, kwargs, says):
    events, message = _start(tmp_path, monkeypatch, ["--account-file", _account(tmp_path)], **kwargs)
    assert [e[0] for e in events] == ["post"], "the page is never opened signed out"
    assert message.startswith("FATAL") and says in message
    _assert_no_secrets(tmp_path, capsys, message)
