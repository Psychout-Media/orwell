"""ORW-1050: the access log carries a per-request duration, and a route that raises an
unhandled exception leaves a traceback with the request path (previously silent 500s)."""

import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.middleware import AccessTimingMiddleware


def _client():
    app = FastAPI()

    @app.get("/ok")
    async def ok():
        return {"ok": True}

    @app.get("/boom")
    async def boom():
        raise RuntimeError("route exploded")

    app.add_middleware(AccessTimingMiddleware)
    return TestClient(app, raise_server_exceptions=False)


def test_access_line_has_method_path_status_and_elapsed_ms(caplog):
    with caplog.at_level(logging.INFO, logger="orwell.access"):
        _client().get("/ok?token=secret&user=someone")
    lines = [r.getMessage() for r in caplog.records if r.name == "orwell.access"]
    assert len(lines) == 1
    assert lines[0].startswith("GET /ok -> 200 in ")
    assert lines[0].endswith(" ms")
    assert "secret" not in lines[0] and "someone" not in lines[0]


def test_unhandled_exception_logs_traceback_with_path(caplog):
    with caplog.at_level(logging.ERROR, logger="orwell.access"):
        resp = _client().get("/boom")
    assert resp.status_code == 500
    recs = [r for r in caplog.records if r.name == "orwell.access"]
    assert len(recs) == 1
    assert "/boom" in recs[0].getMessage() and "500" in recs[0].getMessage()
    assert recs[0].exc_info and recs[0].exc_info[0] is RuntimeError
