"""ORW-179: the tool layer calls the app's own routes IN PROCESS; the loopback token bypass is gone.

Pinned here (roles only, no model, no engine):
  1. the retired loopback headers (X-Orwell-Internal-Token / X-Orwell-Owner) open no gate, from a direct
     loopback peer included;
  2. an in-process call (core.internal_call) passes require_admin / require_entitlement outside the game
     build, but NEVER the Vault unseal or a root operation (even when it acts for an admin account);
  3. fail closed in the game build: the in-process client refuses to be built and the scope mark is ignored;
  4. no tool-layer source still loops back with a token or owner header;
  5. the REAL app (a subprocess, AUTH_ENABLED=true): an unauthenticated loopback request to an admin route,
     and the same request carrying the retired headers, are 401; in the non-game build an in-process call
     reaches the same admin route.
"""
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from core import admin_guard, internal_call, middleware

FE = Path(__file__).resolve().parents[1]


def _request(host="127.0.0.1", headers=None, mark=None, user=None, admins=()):
    class _Mgr:
        is_configured = True
        users = {u: {} for u in admins}

        def is_admin(self, u):
            return u in admins

        def has_entitlement(self, u, name):
            return u in admins

    app = type("A", (), {"state": type("S", (), {"auth_manager": _Mgr()})()})()
    scope = {"type": "http", "method": "POST", "path": "/x", "query_string": b"", "app": app, "client": (host, 5000),
             "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()], "state": {}}
    if mark is not None:
        scope[internal_call._SCOPE_KEY] = mark
    req = Request(scope)
    if user:
        req.state.current_user = user
    return req


ADMIN_GATES = {"require_admin": middleware.require_admin,
               "require_entitlement": lambda r: middleware.require_entitlement(r, "manage_users")}
STRICT_GATES = {"require_vault_reveal": middleware.require_vault_reveal, "require_root_ops": admin_guard.require_root_ops}
ALL_GATES = {**ADMIN_GATES, **STRICT_GATES}


@pytest.mark.parametrize("gate", sorted(ALL_GATES))
@pytest.mark.parametrize("game_build", ["1", "0"])
def test_the_retired_token_headers_open_no_gate_even_from_loopback(monkeypatch, gate, game_build):
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("ORWELL_GAME_BUILD", game_build)
    req = _request(headers={"X-Orwell-Internal-Token": "anything", "X-Orwell-Owner": "probe-admin"}, admins=("probe-admin",))
    with pytest.raises(HTTPException) as refused:
        ALL_GATES[gate](req)
    assert refused.value.status_code in (401, 403)


def test_the_token_plumbing_is_gone():
    assert not hasattr(middleware, "INTERNAL_TOOL_TOKEN") and not hasattr(middleware, "INTERNAL_TOOL_HEADER")
    assert not hasattr(admin_guard, "_has_internal_token")


@pytest.mark.parametrize("gate", sorted(ADMIN_GATES))
def test_an_in_process_call_passes_the_admin_gates_outside_the_game_build(monkeypatch, gate):
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("ORWELL_GAME_BUILD", "0")
    assert ADMIN_GATES[gate](_request(mark=internal_call.InProcessCaller(None), user="internal-tool")) is None


@pytest.mark.parametrize("gate", sorted(STRICT_GATES))
@pytest.mark.parametrize("auth", ["true", "false"])
def test_an_in_process_call_never_unseals_the_vault_or_runs_a_root_op(monkeypatch, gate, auth):
    # even acting for a real admin account, from a direct loopback peer, outside the game build
    monkeypatch.setenv("AUTH_ENABLED", auth)
    monkeypatch.setenv("ORWELL_GAME_BUILD", "0")
    req = _request(mark=internal_call.InProcessCaller("probe-admin"), user="probe-admin", admins=("probe-admin",))
    with pytest.raises(HTTPException) as refused:
        STRICT_GATES[gate](req)
    assert refused.value.status_code == 403


@pytest.mark.parametrize("gate", sorted(ADMIN_GATES))
def test_the_game_build_ignores_the_in_process_mark(monkeypatch, gate):
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.delenv("ORWELL_GAME_BUILD", raising=False)      # the default: the game build
    monkeypatch.delenv("BBAI_GAME_BUILD", raising=False)
    req = _request(mark=internal_call.InProcessCaller(None), user="internal-tool")
    assert internal_call.in_process_caller(req) is None and not middleware.is_internal_tool_request(req)
    with pytest.raises(HTTPException) as refused:
        ADMIN_GATES[gate](req)
    assert refused.value.status_code == 403


def test_the_game_build_refuses_to_build_the_in_process_client(monkeypatch):
    monkeypatch.delenv("ORWELL_GAME_BUILD", raising=False)
    monkeypatch.delenv("BBAI_GAME_BUILD", raising=False)
    with pytest.raises(internal_call.InProcessRefused):
        internal_call.in_process_client()


def test_a_forged_string_mark_is_not_a_caller(monkeypatch):
    monkeypatch.setenv("ORWELL_GAME_BUILD", "0")
    assert internal_call.in_process_caller(_request(mark="internal-tool")) is None
    assert internal_call.in_process_caller(_request(mark={"owner": "probe-admin"})) is None


def test_the_in_process_client_marks_its_calls_and_carries_the_owner(monkeypatch):
    from fastapi import FastAPI
    monkeypatch.setenv("ORWELL_GAME_BUILD", "0")
    app = FastAPI()
    seen = []

    @app.get("/probe")
    async def probe(request: Request):
        c = internal_call.in_process_caller(request)
        seen.append((c is not None, c.owner if c else None, request.headers.get("x-orwell-internal-token")))
        return {"ok": True}

    monkeypatch.setattr(internal_call, "_app", app)

    async def go():
        async with internal_call.in_process_client(owner="probe-owner", timeout=5) as c:
            return (await c.get("/probe")).status_code
    assert asyncio.run(go()) == 200
    assert seen == [(True, "probe-owner", None)]


def test_no_tool_layer_source_loops_back_with_a_token_or_owner_header():
    for rel in ("src/tool_implementations.py", "src/builtin_actions.py", "src/cookbook_serve_lifecycle.py",
                "routes/task_routes.py", "routes/research_routes.py", "core/middleware.py", "core/admin_guard.py", "app.py"):
        src = (FE / rel).read_text(encoding="utf-8")
        for needle in ("INTERNAL_TOOL_TOKEN", "INTERNAL_TOOL_HEADER", "_internal_headers", "_has_internal_token",
                       '"X-Orwell-Owner"', "ORWELL_INTERNAL_TOKEN"):
            assert needle not in src, (rel, needle)


_REAL_APP = r"""
import asyncio, json, os, sys
import httpx
sys.path.insert(0, os.getcwd())
import app as app_mod
from core import internal_call
out = {}
async def go():
    t = httpx.ASGITransport(app=app_mod.app, client=("127.0.0.1", 50000))
    async with httpx.AsyncClient(transport=t, base_url="http://127.0.0.1") as c:
        out["unauth"] = (await c.get("/api/model-endpoints")).status_code
        out["retired"] = (await c.get("/api/model-endpoints", headers={"X-Orwell-Internal-Token": "anything", "X-Orwell-Owner": "probe-admin"})).status_code
    try:
        async with internal_call.in_process_client(system=True, timeout=30) as c:
            out["in_process"] = (await c.get("/api/model-endpoints")).status_code
    except internal_call.InProcessRefused:
        out["in_process"] = "refused"
asyncio.run(go())
print("RESULT " + json.dumps(out))
"""


@pytest.mark.parametrize("game_build", ["1", "0"])
def test_the_real_app_refuses_an_unauthenticated_loopback_admin_call(tmp_path, game_build):
    env = dict(os.environ, AUTH_ENABLED="true", ORWELL_GAME_BUILD=game_build, DATABASE_URL=f"sqlite:///{tmp_path}/app.db")
    env.pop("BBAI_GAME_BUILD", None)
    r = subprocess.run([sys.executable, "-c", _REAL_APP], cwd=str(FE), env=env, capture_output=True, text=True, timeout=240)
    line = next((l for l in r.stdout.splitlines() if l.startswith("RESULT ")), None)
    assert line, (r.returncode, r.stdout[-2000:], r.stderr[-4000:])
    got = json.loads(line[len("RESULT "):])
    assert got["unauth"] == 401 and got["retired"] == 401, got
    if game_build == "1":
        assert got["in_process"] == "refused", got        # fail closed: no in-process path in the game build
    else:
        assert got["in_process"] == 200, got              # the tool layer still reaches its admin routes in process

# -- ORW-1613 items 2+3: the trust rule. The in-process mark stands for an admin only when the tool acts for NO
# account or for an ADMIN account; a tool working for a non-admin account gets that account's own rights. --------

_REAL_APP_OWNERS = r"""
import asyncio, json, os, sys
sys.path.insert(0, os.getcwd())
import app as app_mod
from core import internal_call
from core.auth import AuthManager
mgr = AuthManager(auth_path=os.environ["PROBE_AUTH_PATH"])
mgr.create_user("probe-admin", "a-long-enough-probe-password", is_admin=True)
mgr.create_user("probe-player", "a-long-enough-probe-password", is_admin=False)
app_mod.app.state.auth_manager = mgr
app_mod.auth_manager = mgr          # the AuthMiddleware's own module-level manager
out = {}
async def go():
    for label, owner in (("none", None), ("admin", "probe-admin"), ("player", "probe-player")):
        async with internal_call.in_process_client(owner=owner, system=owner is None, timeout=30) as c:
            out[label] = {
                "require_admin": (await c.get("/api/model-endpoints")).status_code,
                "shell": (await c.post("/api/shell/exec", json={"command": "true"})).status_code,
            }
asyncio.run(go())
print("RESULT " + json.dumps(out))
"""


def test_orw1613_a_tool_working_for_a_non_admin_is_not_an_admin(tmp_path):
    # The real app (AUTH on, game build OFF, the only build where the mark is honoured). A tool call for a
    # non-admin owner reaching an admin route (require_admin) or the shell route is refused; a no-owner call
    # and an admin-owner call behave as before.
    env = dict(os.environ, AUTH_ENABLED="true", ORWELL_GAME_BUILD="0", DATABASE_URL=f"sqlite:///{tmp_path}/app.db",
               PROBE_AUTH_PATH=str(tmp_path / "auth.json"))
    env.pop("BBAI_GAME_BUILD", None)
    r = subprocess.run([sys.executable, "-c", _REAL_APP_OWNERS], cwd=str(FE), env=env, capture_output=True, text=True, timeout=240)
    line = next((l for l in r.stdout.splitlines() if l.startswith("RESULT ")), None)
    assert line, (r.returncode, r.stdout[-2000:], r.stderr[-4000:])
    got = json.loads(line[len("RESULT "):])
    assert got["player"]["require_admin"] == 403, got
    assert got["player"]["shell"] == 403, got
    assert got["none"]["require_admin"] == 200 and got["admin"]["require_admin"] == 200, got
    assert got["none"]["shell"] != 403 and got["admin"]["shell"] != 403, got


@pytest.mark.parametrize("gate", sorted(ADMIN_GATES))
def test_orw1613_the_admin_gates_refuse_a_mark_working_for_a_non_admin(monkeypatch, gate):
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("ORWELL_GAME_BUILD", "0")
    req = _request(mark=internal_call.InProcessCaller("probe-player"), user="probe-player", admins=("probe-admin",))
    with pytest.raises(HTTPException) as refused:
        ADMIN_GATES[gate](req)
    assert refused.value.status_code == 403
    ok = _request(mark=internal_call.InProcessCaller("probe-admin"), user="probe-admin", admins=("probe-admin",))
    assert ADMIN_GATES[gate](ok) is None


def test_orw1613_no_route_checks_the_internal_tool_string():
    # the stamp is an identity label only; every trust decision goes through middleware.is_internal_tool_request
    for path in list((FE / "routes").glob("*.py")) + list((FE / "core").glob("*.py")) + [FE / "src" / "auth_helpers.py"]:
        src = path.read_text(encoding="utf-8")
        assert 'user == "internal-tool"' not in src and "== 'internal-tool'" not in src, path
