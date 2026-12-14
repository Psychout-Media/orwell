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
def rec(owner=None, timeout=30.0):
    c = _orig(owner=owner, timeout=timeout)
    og = c.get
    async def get(url, **kw):
        r = await og(url, **kw)
        LOG.append([owner, url.split("/api", 1)[-1], r.status_code])
        return r
    c.get = get
    return c
ti.in_process_client = rec
async def go():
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
    player = [s for o, _p, s in log if o == "probe-player"]
    admin = [s for o, _p, s in log if o == "probe-admin"]
    assert player and admin, log
    assert set(player) == {403}, log      # every admin-gated read the tool made for the player was refused
    assert 200 in admin and 403 not in admin, log


def test_every_in_process_client_call_names_its_owner_or_says_it_is_system_level():
    bad = []
    for path in [FE / "src" / "tool_implementations.py", FE / "src" / "builtin_actions.py", FE / "src" / "cookbook_serve_lifecycle.py"]:
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "in_process_client(" in line and "def in_process_client" not in line and "import" not in line:
                if "owner=" not in line and "system-level" not in line:
                    bad.append(f"{path.name}:{n}")
    assert not bad, bad
