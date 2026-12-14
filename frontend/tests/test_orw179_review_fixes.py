"""ORW-179 review fixes (PR #4325), roles only, no model, no engine.

  1. the ops scripts refuse to send the admin password over plain http to another machine (loopback and https are fine; an explicit
     override exists), in BOTH scripts;
  2. `Ops._login` (scripts/live-run/live_check.py) against a real local HTTP stub: success, a 2FA account, a wrong password;
  3. the in-process client returns a 500 response when a route crashes (not a raised exception), so the tools' status-code handling runs;
  4. a caller that gives up waiting does not cancel the route: it runs to its end;
  5. the retired-token source guards cover EVERY non-test module, and the install script never names the retired variable.
"""
import asyncio
import importlib
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from core import internal_call

FE = Path(__file__).resolve().parents[1]
ROOT = FE.parent
sys.path.insert(0, str(ROOT / "scripts" / "live-run"))
sys.path.insert(0, str(ROOT / "scripts" / "rehearsal-kit"))
live_check = importlib.import_module("live_check")
sys.path.insert(0, str(FE / "scripts"))
reissue = importlib.import_module("reissue_day_recap")


# -- 1. the plain-http refusal ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("guard", [live_check.refuse_plain_http_login, reissue.refuse_plain_http_login])
def test_the_admin_password_is_not_sent_over_plain_http_to_another_machine(guard, monkeypatch):
    monkeypatch.delenv("ORWELL_OPS_ALLOW_PLAIN_HTTP", raising=False)
    for ok in ("https://dev.example:8443", "http://127.0.0.1:7000", "http://localhost:7000", "http://[::1]:7000"):
        guard(ok)
    for bad in ("http://dev.example:7000", "http://10.0.0.5:7000", "http://dev.example"):
        with pytest.raises(RuntimeError, match="plain http"):
            guard(bad)
    monkeypatch.setenv("ORWELL_OPS_ALLOW_PLAIN_HTTP", "1")
    guard("http://dev.example:7000")


def test_reissue_refuses_before_it_logs_in(monkeypatch, capsys):
    monkeypatch.setenv("ORWELL_OPS_ADMIN_USER", "ops-admin")
    monkeypatch.setenv("ORWELL_OPS_ADMIN_PASSWORD", "role-secret")
    monkeypatch.delenv("ORWELL_OPS_ALLOW_PLAIN_HTTP", raising=False)
    assert reissue.main(["--user", "role-user", "--day", "2", "--base-url", "http://dev.example:7000"]) == 2
    assert "plain http" in capsys.readouterr().err


def test_reissue_with_a_malformed_base_url_exits_cleanly(monkeypatch, capsys):
    monkeypatch.setenv("ORWELL_OPS_ADMIN_USER", "ops-admin")
    monkeypatch.setenv("ORWELL_OPS_ADMIN_PASSWORD", "role-secret")
    monkeypatch.delenv("ORWELL_OPS_ALLOW_PLAIN_HTTP", raising=False)
    assert reissue.main(["--user", "role-user", "--day", "2", "--base-url", "http://[::1"]) == 2  # urlsplit raises ValueError on it
    assert capsys.readouterr().err.strip()


# -- 2. Ops._login against a real local stub ----------------------------------------------------------------------------

class _Login(BaseHTTPRequestHandler):
    answer = {"ok": True}
    status = 200
    seen: list = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
        type(self).seen.append((self.path, body.get("username")))
        out = json.dumps(type(self).answer).encode()
        self.send_response(type(self).status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out)))
        if self.path.endswith("/login") and type(self).answer.get("ok"):
            self.send_header("set-cookie", "sess=abc; Path=/")
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):  # silent
        pass


@pytest.fixture()
def stub():
    _Login.seen = []
    srv = HTTPServer(("127.0.0.1", 0), _Login)   # port 0: no fixed port to race (ORW-1605)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def test_ops_login_success_logs_in_once_and_drops_the_password(stub):
    _Login.answer, _Login.status = {"ok": True}, 200
    ops = live_check.Ops(stub, "ops-admin", "role-secret")
    ops._login()
    assert ops._logged_in and ops._pw is None
    assert _Login.seen == [("/api/auth/login", "ops-admin")]


def test_ops_login_names_a_2fa_account(stub):
    _Login.answer, _Login.status = {"ok": False, "requires_totp": True}, 200
    with pytest.raises(RuntimeError, match="2FA"):
        live_check.Ops(stub, "ops-admin", "role-secret")._login()


def test_ops_login_with_a_wrong_password_is_a_clear_error_without_the_password(stub):
    _Login.answer, _Login.status = {"detail": "bad"}, 401
    with pytest.raises(RuntimeError, match="HTTP 401") as e:
        live_check.Ops(stub, "ops-admin", "role-secret")._login()
    assert "role-secret" not in str(e.value)


def test_ops_login_refuses_plain_http_to_another_machine(monkeypatch):
    monkeypatch.delenv("ORWELL_OPS_ALLOW_PLAIN_HTTP", raising=False)
    with pytest.raises(RuntimeError, match="plain http"):
        live_check.Ops("http://dev.example:7000", "ops-admin", "role-secret")._login()


# -- 3 + 4. the in-process client ---------------------------------------------------------------------------------------

def test_a_route_that_crashes_comes_back_as_a_500_not_an_exception(monkeypatch):
    monkeypatch.setenv("ORWELL_GAME_BUILD", "0")
    app = FastAPI()

    @app.get("/boom")
    async def boom():
        raise ValueError("route crash")

    monkeypatch.setattr(internal_call, "_app", app)

    async def go():
        async with internal_call.in_process_client(system=True, timeout=5) as c:
            return (await c.get("/boom")).status_code
    assert asyncio.run(go()) == 500


def test_a_state_changing_call_that_the_caller_stops_waiting_for_still_finishes(monkeypatch):
    monkeypatch.setenv("ORWELL_GAME_BUILD", "0")
    app = FastAPI()
    state = {"started": False, "finished": False}

    @app.post("/slow")
    async def slow():
        state["started"] = True
        await asyncio.sleep(0.4)
        state["finished"] = True
        return {"ok": True}

    monkeypatch.setattr(internal_call, "_app", app)

    async def go():
        async with internal_call.in_process_client(system=True, timeout=0.1) as c:
            with pytest.raises(Exception):
                await c.post("/slow")
        await asyncio.sleep(0.8)   # the caller is gone; the route keeps running
    asyncio.run(go())
    assert state == {"started": True, "finished": True}


def test_a_state_changing_call_is_cancelled_after_the_grace_if_it_never_ends(monkeypatch):
    monkeypatch.setenv("ORWELL_GAME_BUILD", "0")
    monkeypatch.setattr(internal_call, "SHIELD_GRACE_S", 0.2)
    app = FastAPI()
    state = {"cancelled": False}

    @app.post("/forever")
    async def forever():
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            state["cancelled"] = True
            raise

    monkeypatch.setattr(internal_call, "_app", app)

    async def go():
        async with internal_call.in_process_client(system=True, timeout=0.1) as c:
            with pytest.raises(Exception):
                await c.post("/forever")
        await asyncio.sleep(0.8)
    asyncio.run(go())
    assert state["cancelled"] is True


def test_a_streaming_get_is_cancelled_when_its_caller_times_out(monkeypatch):
    monkeypatch.setenv("ORWELL_GAME_BUILD", "0")
    app = FastAPI()
    state = {"cancelled": False, "chunks": 0}

    from fastapi.responses import StreamingResponse

    @app.get("/events")
    async def events():
        async def gen():
            try:
                while True:
                    state["chunks"] += 1
                    yield b"data: tick\n\n"
                    await asyncio.sleep(0.05)
            except asyncio.CancelledError:
                state["cancelled"] = True
                raise
        return StreamingResponse(gen(), media_type="text/event-stream")

    monkeypatch.setattr(internal_call, "_app", app)

    async def go():
        async with internal_call.in_process_client(system=True, timeout=0.2) as c:
            with pytest.raises(Exception):
                await c.get("/events")
        await asyncio.sleep(0.5)
        seen = state["chunks"]
        await asyncio.sleep(0.3)
        return seen, state["chunks"]
    seen, later = asyncio.run(go())
    assert state["cancelled"] is True
    assert later == seen   # the stream stopped producing when its caller left


def test_a_route_crash_is_logged_with_its_type_and_route_but_no_query(monkeypatch, caplog):
    monkeypatch.setenv("ORWELL_GAME_BUILD", "0")
    app = FastAPI()

    @app.get("/boom")
    async def boom():
        raise ValueError("role-secret-detail")

    monkeypatch.setattr(internal_call, "_app", app)

    async def go():
        async with internal_call.in_process_client(owner="probe-owner", timeout=5) as c:
            return (await c.get("/boom?token=role-secret")).status_code
    with caplog.at_level("ERROR", logger="core.internal_call"):
        assert asyncio.run(go()) == 500
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "ValueError" in text and "GET /boom" in text
    assert "role-secret" not in text and "probe-owner" not in text


# -- 5. the source guards cover every module ----------------------------------------------------------------------------

def test_no_non_test_module_names_the_retired_token_or_owner_header():
    needles = ("INTERNAL_TOOL_TOKEN", "INTERNAL_TOOL_HEADER", "_internal_headers", "_has_internal_token", "ORWELL_INTERNAL_TOKEN",
               "X-Orwell-Internal-Token", "x-orwell-internal-token", "X-Orwell-Owner", "x-orwell-owner")
    here = Path(__file__).name
    history = {"core/internal_call.py"}   # its docstring says what the retired mechanism was
    for f in FE.rglob("*.py"):
        rel = f.relative_to(FE).as_posix()
        if rel.startswith(("tests/", ".venv/", "static/", "data/")) or f.name == here or rel in history:
            continue
        src = f.read_text(encoding="utf-8", errors="ignore")
        for needle in needles:
            assert needle not in src, (rel, needle)


def test_the_install_script_never_names_the_retired_variable():
    install = (ROOT / "deploy" / "orwell-install.sh").read_text()
    assert "ORWELL_INTERNAL_TOKEN" not in install
