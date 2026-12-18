"""ORW-1698 (security): deleting an owner-less cookbook task's calendar event goes through the checked in-process wrapper (ORW-1615), so with accounts configured the call is refused, and is system-level only on a build with no accounts or with auth off.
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
from types import SimpleNamespace
sys.path.insert(0, os.getcwd())
import app as app_mod
from core.auth import AuthManager
from core.internal_call import InProcessRefused
from src import tool_implementations as ti
if os.environ.get("PROBE_ACCOUNTS") == "1":
    mgr = AuthManager(auth_path=os.environ["PROBE_AUTH_PATH"])
    mgr.create_user("probe-admin", "a-long-enough-probe-password", is_admin=True)
    app_mod.app.state.auth_manager = mgr
    app_mod.auth_manager = mgr
    import src.auth_helpers as ah
    ah.shared_auth_manager = lambda fresh=False, **k: mgr   # the wrapper's "are accounts configured" read sees this probe's store
LOG = []
_orig = ti.in_process_client
def rec(owner=None, timeout=30.0, **kw):
    try:
        c = _orig(owner=owner, timeout=timeout, **kw)
    except InProcessRefused:
        LOG.append("refused")
        raise
    LOG.append("client")
    return c
ti.in_process_client = rec
from routes.task_routes import _maybe_cascade_calendar_event
task = SimpleNamespace(task_type="action", action="cookbook_serve", owner="", prompt=json.dumps({"cookbook_event_uid": "probe-uid"}), name="probe")
asyncio.run(_maybe_cascade_calendar_event(task))
print("RESULT " + json.dumps(LOG))
"""


def _run(tmp_path, **extra):
    env = dict(os.environ, ORWELL_GAME_BUILD="0", DATABASE_URL=f"sqlite:///{tmp_path}/app.db", PROBE_AUTH_PATH=str(tmp_path / "auth.json"), **extra)
    env.pop("BBAI_GAME_BUILD", None)
    r = subprocess.run([sys.executable, "-c", _PROBE], cwd=str(FE), env=env, capture_output=True, text=True, timeout=240)
    line = next((l for l in r.stdout.splitlines() if l.startswith("RESULT ")), None)
    assert line, (r.returncode, r.stdout[-2000:], r.stderr[-4000:])
    return json.loads(line[len("RESULT "):])


def test_an_ownerless_task_cascade_is_refused_when_accounts_are_configured(tmp_path):
    assert _run(tmp_path, AUTH_ENABLED="true", PROBE_ACCOUNTS="1") == ["refused"]


def test_an_ownerless_task_cascade_is_a_system_call_when_auth_is_off(tmp_path):
    assert _run(tmp_path, AUTH_ENABLED="false") == ["client"]


def test_the_route_never_marks_a_call_system_level_by_itself():
    src = (FE / "routes" / "task_routes.py").read_text()
    assert not re.search(r"in_process_client\([^)]*system\s*=", src), "task_routes must let the checked wrapper decide an owner-less call"
