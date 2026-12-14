"""ORW-1615 (security): the cookbook and model-serve read tools reach the app in process FOR the dispatching account, not as an ownerless (admin-equivalent) caller.

1. the REAL app (AUTH on, non-game build): the same read tools run for a non-admin account and for an admin account; the admin-gated routes they call answer 403 to the first and 200 to the second;
2. every in_process_client() call in the tool layer either names its owner or says on its line why it is system-level (ORW-1615).
Invented account names only."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

FE = Path(__file__).resolve().parents[1]

_PROBE = r"""
import asyncio, json, os, sys
sys.path.insert(0, os.getcwd())
import app as app_mod
from core.auth import AuthManager
from src import tool_implementations as ti
mgr = AuthManager(auth_path=os.environ["PROBE_AUTH_PATH"])
mgr.create_user("probe-admin", "a-long-enough-probe-password", is_admin=True)
mgr.create_user("probe-player", "a-long-enough-probe-password", is_admin=False)
app_mod.app.state.auth_manager = mgr
app_mod.auth_manager = mgr
LOG = []
_orig = ti.in_process_client
def rec(owner=None, timeout=30.0, **kw):
    c = _orig(owner=owner, timeout=timeout, **kw)
    og, op = c.get, c.post
    async def get(url, **k):
        r = await og(url, **k)
        LOG.append([owner, "GET " + url.split("/api", 1)[-1], r.status_code])
        return r
    async def post(url, **k):
        r = await op(url, **k)
        LOG.append([owner, "POST " + url.split("/api", 1)[-1], r.status_code])
        return r
    c.get, c.post = get, post
    return c
ti.in_process_client = rec
import src.builtin_actions as ba
async def go():
    # a scheduled serve for a non-admin account reaches POST /api/model/serve (admin-gated). Only the non-admin is run: the admin's would launch a real serve.
    await ba.action_cookbook_serve("probe-player", task_name="t", command=json.dumps({"repo_id": "probe/model", "cmd": "true"}))
    for who in ("probe-player", "probe-admin"):
        await ti.do_list_cookbook_servers("{}", owner=who)
        await ti.do_list_cached_models("{}", owner=who)
        await ti.do_list_serve_presets("{}", owner=who)
asyncio.run(go())
print("RESULT " + json.dumps(LOG))
"""


def test_the_read_tools_are_refused_for_a_non_admin_account_and_still_work_for_an_admin(tmp_path):
    env = dict(os.environ, AUTH_ENABLED="true", ORWELL_GAME_BUILD="0", DATABASE_URL=f"sqlite:///{tmp_path}/app.db", PROBE_AUTH_PATH=str(tmp_path / "auth.json"))
    env.pop("BBAI_GAME_BUILD", None)
    r = subprocess.run([sys.executable, "-c", _PROBE], cwd=str(FE), env=env, capture_output=True, text=True, timeout=240)
    line = next((l for l in r.stdout.splitlines() if l.startswith("RESULT ")), None)
    assert line, (r.returncode, r.stdout[-2000:], r.stderr[-4000:])
    log = json.loads(line[len("RESULT "):])
    serve = [s for o, p, s in log if o == "probe-player" and p == "POST /model/serve"]
    assert serve == [403], log            # the non-admin's scheduled cookbook serve is refused at the admin-gated route
    player = [s for o, p, s in log if o == "probe-player" and p.startswith("GET")]
    admin = [s for o, p, s in log if o == "probe-admin" and p.startswith("GET")]
    assert player and admin, log
    assert set(player) == {403}, log      # every admin-gated read the tool made for the player was refused
    assert 200 in admin and 403 not in admin, log


def test_every_in_process_client_call_names_its_owner_or_carries_the_system_marker():
    bad = []
    for path in [FE / "src" / "tool_implementations.py", FE / "src" / "builtin_actions.py", FE / "src" / "cookbook_serve_lifecycle.py"]:
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "in_process_client(" in line and "def in_process_client" not in line and "import" not in line:
                if "owner=" not in line and "system=True" not in line:
                    bad.append(f"{path.name}:{n}")
    assert not bad, bad


def test_a_missing_or_empty_owner_without_the_system_marker_is_refused(monkeypatch):
    import pytest
    from core import internal_call
    monkeypatch.setenv("ORWELL_GAME_BUILD", "0")
    internal_call.bind_app(object())
    try:
        for owner in (None, "", "   "):
            with pytest.raises(internal_call.InProcessRefused):
                internal_call.in_process_client(owner=owner)
        assert internal_call.in_process_client(owner="probe-player") is not None
        assert internal_call.in_process_client(system=True) is not None
    finally:
        internal_call.bind_app(None)


def test_the_tool_layer_wrapper_refuses_a_lost_owner_once_accounts_exist(monkeypatch):
    import pytest
    from core import internal_call
    from src import tool_implementations as ti
    monkeypatch.setenv("ORWELL_GAME_BUILD", "0")
    internal_call.bind_app(object())
    try:
        monkeypatch.setattr("src.tool_security.owner_is_admin_or_single_user", lambda owner: False)  # accounts exist (or the store failed to load)
        with pytest.raises(internal_call.InProcessRefused):
            ti.in_process_client(owner=None)
        monkeypatch.setattr("src.tool_security.owner_is_admin_or_single_user", lambda owner: True)  # a single-user build with no accounts
        assert ti.in_process_client(owner=None) is not None
    finally:
        internal_call.bind_app(None)


def test_an_ownerless_call_is_allowed_when_auth_is_switched_off_and_refused_when_it_is_on(monkeypatch):
    import pytest
    from core import internal_call
    from src import tool_implementations as ti
    monkeypatch.setenv("ORWELL_GAME_BUILD", "0")
    monkeypatch.setattr("src.tool_security.owner_is_admin_or_single_user", lambda owner: False)  # accounts exist
    internal_call.bind_app(object())
    try:
        monkeypatch.setenv("AUTH_ENABLED", "false")
        assert ti.in_process_client(owner=None) is not None      # accounts exist but auth is off: the owner-less tool call is the intended one
        monkeypatch.setenv("AUTH_ENABLED", "true")               # read live: flipping it back refuses again with no restart
        with pytest.raises(internal_call.InProcessRefused):
            ti.in_process_client(owner=None)
    finally:
        internal_call.bind_app(None)


def test_a_value_the_middleware_does_not_read_as_off_leaves_the_owner_less_call_refused(monkeypatch):
    import pytest
    from core import internal_call, middleware
    from src import tool_implementations as ti
    monkeypatch.setenv("ORWELL_GAME_BUILD", "0")
    monkeypatch.setattr("src.tool_security.owner_is_admin_or_single_user", lambda owner: False)
    internal_call.bind_app(object())
    try:
        for odd in ("false\n", " false", "false ", "\nfalse"):
            monkeypatch.setenv("AUTH_ENABLED", odd)
            assert middleware.auth_disabled() is False, repr(odd)
            with pytest.raises(internal_call.InProcessRefused):
                ti.in_process_client(owner=None)
        for off in ("false", "FALSE", "False"):
            monkeypatch.setenv("AUTH_ENABLED", off)
            assert middleware.auth_disabled() is True and ti.in_process_client(owner=None) is not None
    finally:
        internal_call.bind_app(None)
