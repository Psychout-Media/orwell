"""ORW-179: the internal tool token opens admin routes only for the app calling itself over loopback; a leaked token sent from elsewhere is refused."""
import pytest
from fastapi import HTTPException
from starlette.requests import Request

from core import admin_guard, middleware


def _request(host, headers=None):
    hdrs = {middleware.INTERNAL_TOOL_HEADER: middleware.INTERNAL_TOOL_TOKEN, **(headers or {})}
    app = type("A", (), {"state": type("S", (), {"auth_manager": None})()})()
    return Request({"type": "http", "method": "POST", "path": "/x", "query_string": b"", "app": app, "client": (host, 5000),
                    "headers": [(k.lower().encode(), v.encode()) for k, v in hdrs.items()]})


GATES = (middleware.require_admin, middleware.require_vault_reveal, lambda r: middleware.require_entitlement(r, "manage_users"), admin_guard.require_root_ops)


@pytest.mark.parametrize("gate", GATES)
@pytest.mark.parametrize("request_", [("203.0.113.9", None), ("127.0.0.1", {"X-Forwarded-For": "203.0.113.9"}), ("127.0.0.1", {"CF-Connecting-IP": "203.0.113.9"})],
                         ids=["remote", "through-a-proxy", "through-a-tunnel"])
def test_a_forged_call_with_the_real_token_is_refused(monkeypatch, gate, request_):
    monkeypatch.setenv("AUTH_ENABLED", "true")
    with pytest.raises(HTTPException) as refused:
        gate(_request(*request_))
    assert refused.value.status_code in (401, 403)


@pytest.mark.parametrize("gate", GATES)
def test_the_app_calling_itself_still_passes(monkeypatch, gate):
    monkeypatch.setenv("AUTH_ENABLED", "true")
    assert gate(_request("127.0.0.1")) is None
