"""ORW-1627 (security): `shared_auth_manager()` with no request used to build its own AuthManager copy, once, and never reload it. On a first-run box that copy kept saying "no accounts"
after the first admin was created, so `owner_may_use_god_mode_tools` let every non-admin through (and the in-process owner-less single-user exception read the same stale answer) until a restart.
It now returns the app's own manager. Real app in a subprocess (AUTH on, non-game build, no accounts yet). Invented account names only."""
import json
import os
import subprocess
import sys
from pathlib import Path

FE = Path(__file__).resolve().parents[1]

_PROBE = r"""
import json, os, sys
sys.path.insert(0, os.getcwd())
import app as app_mod                                            # the REAL app import: it binds its own manager at startup, nothing here binds by hand
from fastapi.testclient import TestClient
from src import auth_helpers
from src.tool_security import owner_may_use_god_mode_tools, owner_is_admin_or_single_user
from core import internal_call
from src import tool_implementations as ti
mgr = app_mod.auth_manager
out = {}
out["bound_by_the_app"] = auth_helpers.shared_auth_manager() is mgr
# a first-run box: no accounts yet (the live manager is pointed at a scratch folder and emptied; it is still the app's own manager, the one the real setup route closes over)
mgr.auth_path = os.path.join(os.environ["PROBE_DIR"], "auth.json"); mgr._sessions_path = os.path.join(os.environ["PROBE_DIR"], "sessions.json"); mgr._config = {}
out["before_first_admin"] = owner_is_admin_or_single_user("probe-player")      # touches the shared manager while it holds no accounts
client = TestClient(app_mod.app)
r = client.post("/api/auth/setup", json={"username": "probe-admin", "password": "a-long-enough-probe-password"})   # the first admin through the real setup route
out["setup_status"] = r.status_code
mgr.create_user("probe-player", "a-long-enough-probe-password", is_admin=False)
out["player_god_mode"] = owner_may_use_god_mode_tools("probe-player")
out["player_admin"] = owner_is_admin_or_single_user("probe-player")
out["admin_admin"] = owner_is_admin_or_single_user("probe-admin")
try:
    ti.in_process_client(owner=None); out["ownerless_in_process"] = "allowed"
except internal_call.InProcessRefused:
    out["ownerless_in_process"] = "refused"
print("RESULT " + json.dumps(out))
"""


def test_through_the_real_app_a_non_admin_is_refused_right_after_the_first_admin_is_created_without_a_restart(tmp_path):
    env = dict(os.environ, AUTH_ENABLED="true", ORWELL_GAME_BUILD="0", DATABASE_URL=f"sqlite:///{tmp_path}/app.db", PROBE_DIR=str(tmp_path))
    env.pop("BBAI_GAME_BUILD", None)
    r = subprocess.run([sys.executable, "-c", _PROBE], cwd=str(FE), env=env, capture_output=True, text=True, timeout=240)
    line = next((l for l in r.stdout.splitlines() if l.startswith("RESULT ")), None)
    assert line, (r.returncode, r.stdout[-2000:], r.stderr[-4000:])
    got = json.loads(line[len("RESULT "):])
    assert got["bound_by_the_app"] is True, got        # deleting the app's bind line fails here
    assert got["before_first_admin"] is True and got["setup_status"] == 200, got
    assert got["player_god_mode"] is False and got["player_admin"] is False, got
    assert got["admin_admin"] is True, got
    assert got["ownerless_in_process"] == "refused", got   # the single-user exception no longer reads a "no accounts" answer


def test_with_no_live_manager_bound_a_security_reading_starts_from_the_file(tmp_path, monkeypatch):
    """ORW-1627: outside the app (nothing bound) the fallback copy can go stale; the security gates reload it from disk on each reading."""
    from core.auth import AuthManager
    from src import auth_helpers
    from src.tool_security import owner_is_admin_or_single_user
    path = str(tmp_path / "auth.json")
    monkeypatch.setattr(auth_helpers, "_LIVE_AUTH_MANAGER", None)
    monkeypatch.setattr(auth_helpers, "_SHARED_AUTH_MANAGER", AuthManager(auth_path=path))   # the copy, built while no account exists
    assert owner_is_admin_or_single_user("probe-player") is True            # first-run: single-user
    AuthManager(auth_path=path).create_user("probe-admin", "a-long-enough-probe-password", is_admin=True)   # another manager creates the first admin on disk
    AuthManager(auth_path=path).create_user("probe-player", "a-long-enough-probe-password", is_admin=False)
    assert owner_is_admin_or_single_user("probe-player") is False           # the stale copy is not trusted: the reading re-reads the file


def test_the_app_binds_its_own_manager_at_startup():
    src = (FE / "app.py").read_text(encoding="utf-8")
    assert "_bind_live_auth_manager(auth_manager)" in src
    helpers = (FE / "src" / "auth_helpers.py").read_text(encoding="utf-8")
    assert "if _LIVE_AUTH_MANAGER is not None" in helpers
