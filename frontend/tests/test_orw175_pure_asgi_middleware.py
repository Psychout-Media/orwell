"""ORW-175: the app's own middlewares are pure ASGI. BaseHTTPMiddleware ran every request through a task and a memory stream (overhead on
every request, cancel quirks on streamed replies). The security headers and the auth gate now run without it; the headers, the CSP nonce
and the auth decisions are unchanged."""
import asyncio
import re
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from core.middleware import PureDispatchMiddleware, SecurityHeadersMiddleware

FRONTEND = Path(__file__).resolve().parents[1]


def test_no_app_middleware_is_a_base_http_middleware():
    """Source gate: the app and its middleware module define none."""
    for f in (FRONTEND / "app.py", FRONTEND / "core" / "middleware.py"):
        src = f.read_text(encoding="utf-8")
        assert not re.search(r"^\s*class \w+\(BaseHTTPMiddleware\)", src, re.M), f"{f.name} defines a BaseHTTPMiddleware"
    assert re.search(r"class AuthMiddleware\(_PureDispatch\)", (FRONTEND / "app.py").read_text(encoding="utf-8"))


def _app():
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/")
    def root(request: Request):
        return {"nonce": request.state.csp_nonce}

    @app.get("/api/tools/x/render")
    def tool():
        return {"ok": True}

    @app.get("/stream")
    def stream():
        async def gen():
            for i in range(3):
                yield f"chunk{i}\n"
                await asyncio.sleep(0)
        return StreamingResponse(gen(), media_type="text/plain")

    return app


def test_security_headers_and_the_nonce_the_handler_sees():
    r = TestClient(_app()).get("/")
    nonce = r.json()["nonce"]
    assert re.fullmatch(r"[0-9a-f]{32}", nonce)
    assert f"'nonce-{nonce}'" in r.headers["content-security-policy"], "the CSP carries the nonce the handler was given"
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer" and "camera=()" in r.headers["permissions-policy"]
    assert "strict-transport-security" not in r.headers
    assert TestClient(_app()).get("/", headers={"X-Forwarded-Proto": "https"}).headers["strict-transport-security"].startswith("max-age=")


def test_a_tool_render_keeps_its_own_framing_and_a_stream_gets_its_headers_and_every_chunk():
    c = TestClient(_app())
    t = c.get("/api/tools/x/render")
    assert "x-frame-options" not in t.headers and "content-security-policy" not in t.headers
    s = c.get("/stream")
    assert s.text == "chunk0\nchunk1\nchunk2\n" and s.headers["x-content-type-options"] == "nosniff"


def test_the_dispatch_shim_answers_or_passes_on_and_leaves_websockets_alone():
    from starlette.responses import JSONResponse

    class Gate(PureDispatchMiddleware):
        async def dispatch(self, request, call_next):
            if request.url.path == "/deny":
                return JSONResponse({"error": "no"}, status_code=401)
            request.state.who = "role"
            return await call_next(request)

    app = FastAPI()
    app.add_middleware(Gate)

    @app.get("/ok")
    def ok(request: Request):
        return {"who": request.state.who}

    @app.websocket("/ws")
    async def ws(websocket: WebSocket):
        await websocket.accept()
        await websocket.send_text("hi")
        await websocket.close()

    c = TestClient(app)
    assert c.get("/deny").status_code == 401
    assert c.get("/ok").json() == {"who": "role"}, "state set in dispatch reaches the handler"
    with c.websocket_connect("/ws") as w:
        assert w.receive_text() == "hi"
