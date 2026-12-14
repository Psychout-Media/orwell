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
import app as app_mod
from core.auth import AuthManager
from src import auth_helpers
from src.tool_security import owner_may_use_god_mode_tools, owner_is_admin_or_single_user
mgr = AuthManager(auth_path=os.environ["PROBE_AUTH_PATH"])      # a first-run box: no accounts yet
app_mod.app.state.auth_manager = mgr
app_mod.auth_manager = mgr
auth_helpers.bind_live_auth_manager(mgr)                         # what app.py does at startup with its own manager
out = {}
out["same_object"] = auth_helpers.shared_auth_manager() is mgr
out["before_first_admin"] = owner_is_admin_or_single_user("probe-player")   # touches the shared manager while it holds no accounts: single-user
mgr.create_user("probe-admin", "a-long-enough-probe-password", is_admin=True)   # the first admin is created through the live manager
mgr.create_user("probe-player", "a-long-enough-probe-password", is_admin=False)
out["player_god_mode"] = owner_may_use_god_mode_tools("probe-player")
out["player_admin"] = owner_is_admin_or_single_user("probe-player")
out["admin_admin"] = owner_is_admin_or_single_user("probe-admin")
print("RESULT " + json.dumps(out))
"""


def test_a_non_admin_is_refused_god_mode_tools_right_after_the_first_admin_is_created_without_a_restart(tmp_path):
    env = dict(os.environ, AUTH_ENABLED="true", ORWELL_GAME_BUILD="0", DATABASE_URL=f"sqlite:///{tmp_path}/app.db", PROBE_AUTH_PATH=str(tmp_path / "auth.json"))
    env.pop("BBAI_GAME_BUILD", None)
    r = subprocess.run([sys.executable, "-c", _PROBE], cwd=str(FE), env=env, capture_output=True, text=True, timeout=240)
    line = next((l for l in r.stdout.splitlines() if l.startswith("RESULT ")), None)
    assert line, (r.returncode, r.stdout[-2000:], r.stderr[-4000:])
    got = json.loads(line[len("RESULT "):])
    assert got["same_object"] is True, got
    assert got["before_first_admin"] is True, got      # no accounts yet: the single-user reading is right at that moment
    assert got["player_god_mode"] is False and got["player_admin"] is False, got   # and the moment an admin exists, a non-admin is refused
    assert got["admin_admin"] is True, got


def test_the_app_binds_its_own_manager_at_startup():
    src = (FE / "app.py").read_text(encoding="utf-8")
    assert "_bind_live_auth_manager(auth_manager)" in src
    helpers = (FE / "src" / "auth_helpers.py").read_text(encoding="utf-8")
    assert "if _LIVE_AUTH_MANAGER is not None" in helpers
