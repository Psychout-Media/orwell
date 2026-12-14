"""ORW-1615 review: a cookbook read the account may not make (HTTP 403) is an access error, never 'nothing saved'."""
import asyncio
import types

from src import tool_implementations as ti


class _Resp:
    status_code = 403
    headers = {"content-type": "application/json"}

    def json(self):
        return {"detail": "forbidden"}


class _Client:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, *a, **k):
        return _Resp()


def _denied(monkeypatch):
    monkeypatch.setattr(ti, "in_process_client", lambda *a, **k: _Client())


def test_a_denied_preset_list_is_an_error_not_an_empty_list(monkeypatch):
    _denied(monkeypatch)
    out = asyncio.run(ti.do_list_serve_presets("", owner="someone"))
    assert out["exit_code"] == 1 and "denied" in out["error"].lower()


def test_a_denied_server_list_is_an_error_not_an_empty_list(monkeypatch):
    _denied(monkeypatch)
    out = asyncio.run(ti.do_list_cookbook_servers("", owner="someone"))
    assert out["exit_code"] == 1 and "denied" in out["error"].lower()
