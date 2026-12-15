"""ORW-1472: the 45-second request limit must never answer an error for work that finished.

Mechanism (reproduced below): the old limit was `wait_for(call_next(request), 45)` on Starlette's BaseHTTPMiddleware. `call_next`
runs the handler in the OUTER task group, so the timeout stops only the wait for the first response message. The handler runs on to
its end, its real answer goes into a closed stream, and the player gets 504 for work that succeeded.

These tests make no model call and cost nothing: a tiny FastAPI app with handlers that sleep (limit 0.15 s, handlers 0.5 s) drives
the real middleware class through its ASGI interface.
"""
import asyncio
import json
import os
import time

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

from src import request_limit
from src.request_limit import POLL_PREFIX, RequestLimitMiddleware

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIMIT = 0.15


class Resp:
    def __init__(self, msgs, elapsed):
        self.status = msgs[0]["status"]
        self.headers = {k.decode().lower(): v.decode() for k, v in msgs[0]["headers"]}
        self.body = b"".join(m.get("body", b"") for m in msgs[1:] if m["type"] == "http.response.body")
        self.elapsed = elapsed

    def json(self):
        return json.loads(self.body)


async def call(asgi, method="GET", path="/", body=b"", headers=None, user=None):
    hdrs = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    if body:
        hdrs.append((b"content-length", str(len(body)).encode()))
    scope = {"type": "http", "method": method, "path": path, "query_string": b"", "headers": hdrs,
             "client": ("203.0.113.9", 1), "state": {"current_user": user} if user else {}}
    sent = False
    msgs = []

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        await asyncio.Event().wait()   # a live connection: never disconnects

    async def send(m):
        msgs.append(m)

    t0 = time.monotonic()
    await asgi(scope, receive, send)
    return Resp(msgs, time.monotonic() - t0)


class World:
    """Handlers with counters, so a test can prove a handler ran exactly once and finished."""

    def __init__(self):
        self.runs = {}
        self.finished = {}
        self.cancelled = {}
        self.hang = asyncio.Event()
        self.app = FastAPI()
        a = self.app

        def mark(name):
            self.runs[name] = self.runs.get(name, 0) + 1

        @a.get("/slow")
        async def slow():
            mark("slow")
            await asyncio.sleep(0.35)
            self.finished["slow"] = True
            return {"answer": "the real result"}

        @a.get("/fast")
        async def fast():
            mark("fast")
            return {"answer": "quick"}

        @a.post("/spend")
        async def spend(request: Request):
            mark("spend")
            data = await request.json()
            await asyncio.sleep(float(data.get("sleep", 0)))   # reads the body AFTER the limit when slow
            self.finished["spend"] = True
            return {"charged": data.get("amount", 1), "n": self.runs["spend"]}

        @a.post("/spend-fast")
        async def spend_fast():
            mark("spend-fast")
            return {"n": self.runs["spend-fast"]}

        @a.post("/refuse")
        async def refuse():
            mark("refuse")
            return JSONResponse({"error": "stale"}, status_code=409)

        @a.post("/boom")
        async def boom():
            mark("boom")
            return JSONResponse({"error": "engine unreachable"}, status_code=502)

        @a.get("/hang")
        async def hang():
            mark("hang")
            try:
                await self.hang.wait()
            except asyncio.CancelledError:
                self.cancelled["hang"] = True
                raise
            return {"never": True}

        @a.post("/hang-post")
        async def hang_post():
            mark("hang-post")
            try:
                await self.hang.wait()
            except asyncio.CancelledError:
                self.cancelled["hang-post"] = True
                raise

        @a.post("/decision")
        async def decision():
            mark("decision")
            try:
                await self.hang.wait()
            except asyncio.CancelledError:
                self.cancelled["decision"] = True
                raise

        @a.get("/crash-late")
        async def crash_late():
            mark("crash-late")
            await asyncio.sleep(0.4)
            raise RuntimeError("boom after the limit")

        @a.get("/crash-now")
        async def crash_now():
            mark("crash-now")
            raise RuntimeError("boom at once")

        @a.get("/stream")
        async def stream():
            async def gen():
                for i in range(4):
                    await asyncio.sleep(0.1)   # 0.4 s in all, past the limit, but the answer STARTED at once
                    yield f"chunk{i};".encode()
            return StreamingResponse(gen(), media_type="text/plain")

        @a.get("/big")
        async def big():
            mark("big")
            await asyncio.sleep(0.4)
            return JSONResponse({"blob": "x" * 5000})

        @a.get("/exempt/slow")
        async def exempt_slow():
            mark("exempt")
            await asyncio.sleep(0.4)
            return {"answer": "exempt"}


@pytest.fixture
def soft(monkeypatch):
    seen = []
    monkeypatch.setattr(request_limit, "record_soft_failure",
                        lambda cls, exc, *, corrected=None, **ctx: seen.append({"class": cls, "exc": str(exc), "corrected": corrected, **ctx}))
    return seen


def make(world, **kw):
    kw.setdefault("limit", LIMIT)
    kw.setdefault("ceiling", 0.6)
    kw.setdefault("exempt_prefixes", ("/exempt",))
    kw.setdefault("retry_safe_paths", ("/decision",))
    return RequestLimitMiddleware(world.app, **kw)


# --------------------------------------------------------------------------- the mechanism, on the OLD pattern
def test_old_wait_for_call_next_answers_504_and_the_handler_still_finishes():
    """Documents the bug on the pattern this change replaces: same Starlette, same shape as the old app.py middleware."""
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import JSONResponse as J
    from starlette.testclient import TestClient
    done = []

    class Old(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            try:
                return await asyncio.wait_for(call_next(request), timeout=0.2)
            except asyncio.TimeoutError:
                return J({"detail": "Request exceeded 0s timeout"}, status_code=504)

    app = FastAPI()
    app.add_middleware(Old)

    @app.get("/slow")
    async def slow():
        await asyncio.sleep(0.6)
        done.append(1)
        return {"ok": True}

    r = TestClient(app).get("/slow")
    assert r.status_code == 504 and done == [1], "the handler finished its work and the caller was still told 504"


# --------------------------------------------------------------------------- 1. slow but succeeds
async def test_slow_but_successful_handler_is_not_answered_with_an_error_and_the_result_is_delivered_once(soft):
    w = World()
    mw = make(w)
    r = await call(mw, path="/slow", user="kevin")
    assert r.status == 202 and r.headers["x-orwell-pending"], "no error: the request is told it is still working"
    assert abs(r.elapsed - LIMIT) < 0.2
    assert r.json()["pending"] is True
    assert not w.finished.get("slow"), "the handler is still working when the limit passes (and is not cancelled)"
    token = r.headers["x-orwell-pending"]
    got = await call(mw, path=POLL_PREFIX + token, user="kevin")
    assert got.status == 200 and got.json() == {"answer": "the real result"}, "the REAL answer reaches the client, byte for byte"
    assert w.finished["slow"] is True and w.runs["slow"] == 1, "the work ran once"
    again = await call(mw, path=POLL_PREFIX + token, user="kevin")
    assert again.status == 200 and again.json() == got.json() and w.runs["slow"] == 1, "re-collecting never re-runs it"
    # the overrun is recorded with the route named (never silent)
    assert [s["class"] for s in soft] == ["request:over-limit"] and soft[0]["route"] == "GET /slow"
    assert soft[0]["corrected"]


async def test_a_fast_request_is_untouched_and_nothing_is_held():
    w = World()
    mw = make(w)
    r = await call(mw, path="/fast")
    assert r.status == 200 and r.json() == {"answer": "quick"} and "x-orwell-pending" not in r.headers
    assert not mw.by_token and not mw.by_key


async def test_a_response_that_starts_in_time_is_relayed_live_even_if_its_body_runs_past_the_limit():
    w = World()
    mw = make(w)
    r = await call(mw, path="/stream")
    assert r.status == 200 and r.body == b"chunk0;chunk1;chunk2;chunk3;", "the limit measures time to the answer, not the length of a stream"
    assert not mw.by_token


async def test_exempt_prefixes_are_not_limited_at_all():
    w = World()
    mw = make(w)
    r = await call(mw, path="/exempt/slow")
    assert r.status == 200 and r.json() == {"answer": "exempt"} and w.runs["exempt"] == 1


async def test_a_body_sent_with_the_request_is_still_there_when_a_detached_handler_reads_it(soft):
    w = World()
    mw = make(w)
    r = await call(mw, "POST", "/spend", body=json.dumps({"sleep": 0.4, "amount": 7}).encode(), user="kevin")
    assert r.status == 202
    got = await call(mw, path=POLL_PREFIX + r.headers["x-orwell-pending"], user="kevin")
    assert got.status == 200 and got.json()["charged"] == 7


# --------------------------------------------------------------------------- 2. true hang / true failure
async def test_a_true_hang_ends_is_recorded_and_the_client_is_told_the_truth(soft):
    w = World()
    mw = make(w)
    r = await call(mw, path="/hang", user="kevin")
    assert r.status == 202
    got = await call(mw, path=POLL_PREFIX + r.headers["x-orwell-pending"], user="kevin")   # holds until the ceiling
    assert got.status == 504 and got.json()["failed"] is True
    assert "did not finish" in got.json()["detail"]
    assert got.json()["retry_safe"] is True, "a GET is safe to repeat"
    await asyncio.sleep(0.05)
    assert w.cancelled.get("hang") is True, "the handler really was cancelled where it was awaiting"
    classes = [s["class"] for s in soft]
    assert classes == ["request:over-limit", "request:handler-hung"]
    hung = soft[1]
    assert hung["route"] == "GET /hang" and hung["corrected"] is None and "elapsed_s" in hung and "did not finish" in hung["what"]


async def test_a_hung_write_is_not_called_safe_to_repeat_unless_the_route_says_so(soft):
    w = World()
    mw = make(w)
    plain = await call(mw, "POST", "/hang-post", body=b"{}", user="kevin")
    decision = await call(mw, "POST", "/decision", body=b"{}", user="kevin")
    p = await call(mw, path=POLL_PREFIX + plain.headers["x-orwell-pending"], user="kevin")
    d = await call(mw, path=POLL_PREFIX + decision.headers["x-orwell-pending"], user="kevin")
    assert p.status == 504 and p.json()["retry_safe"] is False
    assert d.status == 504 and d.json()["retry_safe"] is True


async def test_a_handler_that_fails_after_the_limit_is_recorded_and_reported_not_lost(soft):
    w = World()
    mw = make(w, ceiling=5)
    r = await call(mw, path="/crash-late", user="kevin")
    assert r.status == 202
    got = await call(mw, path=POLL_PREFIX + r.headers["x-orwell-pending"], user="kevin")
    assert got.status == 500 and got.json()["failed"] is True and "RuntimeError" in got.json()["detail"]
    assert b"boom after" not in got.body, "the exception message never reaches the player"
    assert soft[-1]["class"] == "request:handler-failed" and soft[-1]["route"] == "GET /crash-late"


async def test_a_handler_error_before_the_limit_propagates_as_it_always_did():
    w = World()
    mw = make(w)
    with pytest.raises(RuntimeError, match="at once"):
        await call(mw, path="/crash-now")


async def test_an_answer_too_large_to_hold_is_reported_truthfully_not_dropped(soft):
    w = World()
    mw = make(w, body_cap=1000)
    r = await call(mw, path="/big", user="kevin")
    assert r.status == 202
    got = await call(mw, path=POLL_PREFIX + r.headers["x-orwell-pending"], user="kevin")
    assert got.status == 502 and "too large to hold" in got.json()["detail"]
    assert soft[-1]["class"] == "request:handler-failed"


# --------------------------------------------------------------------------- 3. a repeat of the same request
async def test_repeat_of_a_slow_write_joins_the_run_and_never_charges_twice(soft):
    w = World()
    mw = make(w, ceiling=5)
    body = json.dumps({"sleep": 0.5, "amount": 3}).encode()
    h = {"X-Orwell-Request-Id": "rid-aaaaaaaa-1"}
    first = asyncio.ensure_future(call(mw, "POST", "/spend", body=body, headers=h, user="kevin"))
    await asyncio.sleep(0.05)
    repeat = await call(mw, "POST", "/spend", body=body, headers=h, user="kevin")   # while it is still running
    r1 = await first
    assert r1.status == 202 and repeat.status == 202
    assert repeat.headers["x-orwell-pending"] == r1.headers["x-orwell-pending"], "the repeat is handed the SAME held result"
    got = await call(mw, path=POLL_PREFIX + r1.headers["x-orwell-pending"], user="kevin")
    assert got.status == 200 and got.json() == {"charged": 3, "n": 1}
    after = await call(mw, "POST", "/spend", body=body, headers=h, user="kevin")   # after it finished
    assert after.status == 200 and after.json() == {"charged": 3, "n": 1}, "replayed, byte for byte"
    assert w.runs["spend"] == 1, "the handler ran exactly once for three requests"


async def test_repeat_of_a_quick_write_replays_the_first_answer():
    w = World()
    mw = make(w)
    h = {"X-Orwell-Request-Id": "rid-quick-0001"}
    a = await call(mw, "POST", "/spend-fast", body=b"{}", headers=h, user="kevin")
    b = await call(mw, "POST", "/spend-fast", body=b"{}", headers=h, user="kevin")
    assert a.status == b.status == 200 and a.json() == b.json() == {"n": 1} and w.runs["spend-fast"] == 1


async def test_a_refusal_below_500_is_replayed_but_a_server_failure_is_released_so_a_repeat_really_retries():
    w = World()
    mw = make(w)
    h = {"X-Orwell-Request-Id": "rid-refuse-001"}
    await call(mw, "POST", "/refuse", body=b"{}", headers=h, user="kevin")
    again = await call(mw, "POST", "/refuse", body=b"{}", headers=h, user="kevin")
    assert again.status == 409 and w.runs["refuse"] == 1
    h2 = {"X-Orwell-Request-Id": "rid-boom-00001"}
    await call(mw, "POST", "/boom", body=b"{}", headers=h2, user="kevin")
    retry = await call(mw, "POST", "/boom", body=b"{}", headers=h2, user="kevin")
    assert retry.status == 502 and w.runs["boom"] == 2, "a 502 is a failure: the repeat runs again (fail and retry)"


async def test_a_hung_run_is_released_so_the_repeat_runs_again(soft):
    w = World()
    mw = make(w)
    h = {"X-Orwell-Request-Id": "rid-hang-00001"}
    r = await call(mw, "POST", "/decision", body=b"{}", headers=h, user="kevin")
    await call(mw, path=POLL_PREFIX + r.headers["x-orwell-pending"], user="kevin")   # ends at the ceiling
    r2 = await call(mw, "POST", "/decision", body=b"{}", headers=h, user="kevin")
    assert r2.status == 202 and w.runs["decision"] == 2


async def test_request_ids_do_not_cross_users_or_routes():
    w = World()
    mw = make(w)
    h = {"X-Orwell-Request-Id": "rid-shared-001"}
    await call(mw, "POST", "/spend-fast", body=b"{}", headers=h, user="kevin")
    await call(mw, "POST", "/spend-fast", body=b"{}", headers=h, user="ryne")
    assert w.runs["spend-fast"] == 2
    await call(mw, "POST", "/refuse", body=b"{}", headers=h, user="kevin")
    assert w.runs["refuse"] == 1


async def test_a_request_without_an_id_or_a_get_is_never_deduplicated():
    w = World()
    mw = make(w)
    await call(mw, "POST", "/spend-fast", body=b"{}", user="kevin")
    await call(mw, "POST", "/spend-fast", body=b"{}", user="kevin")
    await call(mw, path="/fast", headers={"X-Orwell-Request-Id": "rid-get-000001"})
    await call(mw, path="/fast", headers={"X-Orwell-Request-Id": "rid-get-000001"})
    assert w.runs["spend-fast"] == 2 and w.runs["fast"] == 2


# --------------------------------------------------------------------------- the held answer belongs to its owner
async def test_only_the_owner_can_collect_a_held_answer(soft):
    w = World()
    mw = make(w)
    r = await call(mw, path="/slow", user="kevin")
    token = r.headers["x-orwell-pending"]
    other = await call(mw, path=POLL_PREFIX + token, user="ryne")
    anon = await call(mw, path=POLL_PREFIX + token)
    bogus = await call(mw, path=POLL_PREFIX + "nope", user="kevin")
    assert other.status == anon.status == bogus.status == 404
    mine = await call(mw, path=POLL_PREFIX + token, user="kevin")
    assert mine.status == 200


async def test_a_poll_for_work_still_running_answers_pending_again_with_the_same_token(soft):
    w = World()
    mw = make(w, poll_hold=0.05, ceiling=5)
    r = await call(mw, path="/slow", user="kevin")
    p = await call(mw, path=POLL_PREFIX + r.headers["x-orwell-pending"], user="kevin")
    assert p.status == 202 and p.headers["x-orwell-pending"] == r.headers["x-orwell-pending"]


async def test_held_answers_expire_and_the_table_is_bounded(soft, monkeypatch):
    w = World()
    mw = make(w, result_ttl=0.05)
    r = await call(mw, path="/slow", user="kevin")
    token = r.headers["x-orwell-pending"]
    assert (await call(mw, path=POLL_PREFIX + token, user="kevin")).status == 200
    await asyncio.sleep(0.1)
    monkeypatch.setattr(mw, "_last_sweep", -1e9)
    assert (await call(mw, path=POLL_PREFIX + token, user="kevin")).status == 404


# --------------------------------------------------------------------------- wiring
def test_app_py_uses_the_new_limit_and_no_longer_wraps_call_next_in_wait_for():
    src = open(os.path.join(FRONTEND, "app.py"), encoding="utf-8").read()
    assert "add_middleware(_RequestLimitMiddleware" in src
    assert "wait_for(call_next" not in src and "_RequestTimeoutMiddleware" not in src
    assert "status_code=504" not in src.split("REQUEST LIMIT (ORW-1472")[1].split("# ========= AUTH =========")[0]


def test_the_retry_safe_routes_are_real_routes_and_the_page_script_loads_before_the_coalescer():
    src = open(os.path.join(FRONTEND, "app.py"), encoding="utf-8").read()
    block = src.split("_RETRY_SAFE_AFTER_FAILURE = (")[1].split(")")[0]
    paths = [p.strip().strip('",') for p in block.split("\n") if p.strip().startswith('"')]
    routes = open(os.path.join(FRONTEND, "routes", "orwell_routes.py"), encoding="utf-8").read()
    assert paths and all(f'"{p[len("/api/orwell"):]}"' in routes for p in paths), paths
    html = open(os.path.join(FRONTEND, "static", "index.html"), encoding="utf-8").read()
    assert html.index("orwellPendingResult.js") < html.index("orwellReadCoalesce.js")
    assert html.index("orwellPendingResult.js") < html.index("hljsLazy.js")


# --------------------------------------------------------------------------- the real stack: uvicorn + BaseHTTPMiddleware on both sides
def test_over_a_real_server_with_base_http_middleware_around_it_the_client_gets_the_real_answer():
    import socket
    import threading

    import httpx
    import uvicorn
    from starlette.middleware.base import BaseHTTPMiddleware

    class Pass(BaseHTTPMiddleware):   # stands in for AuthMiddleware (outside) and SecurityHeaders (inside)
        async def dispatch(self, request, call_next):
            resp = await call_next(request)
            resp.headers["X-Pass"] = "1"
            return resp

    w = World()
    w.app.add_middleware(Pass)                                                   # inner
    w.app.add_middleware(RequestLimitMiddleware, limit=LIMIT, ceiling=5)        # the limit
    w.app.add_middleware(Pass)                                                   # outer
    from _ports import free_port  # ORW-1606: a held port, not a probe closed before the server binds
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(w.app, host="127.0.0.1", port=port, log_level="error"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        base = f"http://127.0.0.1:{port}"
        t0 = time.monotonic()
        r = httpx.get(base + "/slow", timeout=10)
        assert r.status_code == 202 and time.monotonic() - t0 < 0.3, "answered at the limit, not an error"
        got = httpx.get(base + POLL_PREFIX + r.headers["x-orwell-pending"], timeout=10)
        assert got.status_code == 200 and got.json() == {"answer": "the real result"} and got.headers["x-pass"] == "1"
        assert w.runs["slow"] == 1
    finally:
        server.should_exit = True
        th.join(timeout=5)
