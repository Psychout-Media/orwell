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
    assert " ms rid=" in lines[0]  # ORW-1438
    assert "secret" not in lines[0] and "someone" not in lines[0]


def test_unhandled_exception_logs_traceback_with_path(caplog):
    with caplog.at_level(logging.ERROR, logger="orwell.access"):
        resp = _client().get("/boom")
    assert resp.status_code == 500
    recs = [r for r in caplog.records if r.name == "orwell.access"]
    assert len(recs) == 1
    assert "/boom" in recs[0].getMessage() and "500" in recs[0].getMessage()
    assert recs[0].exc_info and recs[0].exc_info[0] is RuntimeError


# ORW-1438: a request id on every access line and on the response.
def test_every_line_has_a_request_id_that_matches_the_response_header(caplog):
    with caplog.at_level(logging.INFO, logger="orwell.access"):
        r = _client().get("/ok")
    rid = r.headers["x-request-id"]
    assert rid and len(rid) >= 8
    lines = [x.getMessage() for x in caplog.records if x.name == "orwell.access"]
    assert lines[0].endswith(f" rid={rid}")


def test_a_plain_caller_id_is_kept_and_an_odd_one_replaced(caplog):
    c = _client()
    with caplog.at_level(logging.INFO, logger="orwell.access"):
        kept = c.get("/ok", headers={"x-request-id": "proxy-abc.123"})
        odd = c.get("/ok", headers={"x-request-id": "bad id with spaces\tand more"})
    assert kept.headers["x-request-id"] == "proxy-abc.123"
    assert odd.headers["x-request-id"] != "bad id with spaces\tand more" and " " not in odd.headers["x-request-id"]
    lines = [x.getMessage() for x in caplog.records if x.name == "orwell.access"]
    assert lines[0].endswith(" rid=proxy-abc.123") and lines[1].endswith(f" rid={odd.headers['x-request-id']}")


def test_two_requests_get_two_ids_and_the_500_line_carries_its_id(caplog):
    c = _client()
    with caplog.at_level(logging.INFO, logger="orwell.access"):
        a, b = c.get("/ok").headers["x-request-id"], c.get("/ok").headers["x-request-id"]
        c.get("/boom", headers={"x-request-id": "req-500"})
    assert a != b
    err = [x for x in caplog.records if x.levelno == logging.ERROR][0]
    assert err.getMessage().endswith("rid=req-500")
