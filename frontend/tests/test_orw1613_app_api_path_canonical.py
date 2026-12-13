"""ORW-1613: the agent's app_api blocklist runs on the path the server routes.

The generic `app_api` loopback refuses sensitive prefixes (admin, users,
tokens, auth, shell, ...). The check used to run on the RAW agent-supplied
string, while httpx resolves dot segments and the ASGI server percent-decodes
the path afterwards, so an escaped or dot-segment path reached a blocked route
carrying the in-process tool token. These tests pin that every such spelling is
refused before any request is made, that legitimate paths still go through,
and that the URL actually requested is the canonical path that was checked.
Roles only: no names.
"""

import asyncio
import json
from urllib.parse import unquote

import httpx
import pytest

import src.tool_implementations as ti


class _FakeResponse:
    status_code = 200
    text = "{}"

    def json(self):
        return {"ok": True}


class _RecordingClient:
    calls = []

    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def request(self, method, url, **kw):
        _RecordingClient.calls.append((method, url, kw))
        return _FakeResponse()


@pytest.fixture
def recorder(monkeypatch):
    _RecordingClient.calls = []
    monkeypatch.setattr(httpx, "AsyncClient", _RecordingClient)
    # ORW-179 moves these calls onto an in-process client; record either seam.
    monkeypatch.setattr(ti, "in_process_client", _RecordingClient, raising=False)
    return _RecordingClient.calls


def _call(path, method="GET", **extra):
    args = {"action": "call", "path": path, "method": method, **extra}
    return asyncio.run(ti.do_app_api(json.dumps(args), owner="regular-user"))


# Each of these would reach a blocked route (or is a spelling the bridge has no
# reason to accept); every one must be refused with no request sent.
BYPASS_PATHS = [
    pytest.param("/api/%61dmin/users", id="percent-encoded-letter"),
    pytest.param("/api/notes/../admin/users", id="dot-dot-segment"),
    pytest.param("/api/%2561dmin/users", id="double-encoded"),
    pytest.param("/api/ad%6Din/users", id="mixed-case-escape"),
    pytest.param("/API/Admin/users", id="mixed-case-path"),
    pytest.param("/api/x/../admin/.", id="trailing-dot-segment"),
    pytest.param("/api/x/y/../../users/", id="dot-dot-to-bare-prefix"),
    pytest.param("/api//admin/users", id="double-slash"),
    pytest.param("//api/tokens", id="leading-double-slash"),
    pytest.param("/api%2fadmin/users", id="encoded-slash"),
    pytest.param("/api/notes\\..\\admin", id="backslash"),
    pytest.param("/api/%5cadmin", id="encoded-backslash"),
    pytest.param("/api/admin%00/users", id="encoded-nul"),
    pytest.param("/api/%3Fx/../admin/users", id="encoded-query-delimiter"),
    pytest.param("/api/notes%23/../../api/shell/exec", id="encoded-fragment"),
    pytest.param("/api/x/%2e%2e/admin/users", id="encoded-dot-segment"),
]


@pytest.mark.parametrize("path", BYPASS_PATHS)
def test_orw1613_app_api_refuses_noncanonical_blocked_paths(recorder, path):
    result = _call(path)
    assert result.get("exit_code") == 1, result
    assert recorder == [], f"request was sent for {path!r}: {recorder}"


def test_orw1613_method_blocklist_also_runs_on_canonical_path(recorder):
    # POST to the whole-file cookbook state is blocked; an escaped spelling must be too.
    result = _call("/api/cookbook/%73tate", method="POST", body={"tasks": []})
    assert result.get("exit_code") == 1, result
    assert recorder == []


LEGIT_PATHS = [
    ("/api/cookbook/gpus", "/api/cookbook/gpus", []),
    ("api/cookbook/gpus", "/api/cookbook/gpus", []),
    ("/api/sessions/", "/api/sessions/", []),
    ("/api/notes/abc-123", "/api/notes/abc-123", []),
    ("/api/sessions?limit=5", "/api/sessions", [("limit", "5")]),
    # A query string that only LOOKS like a path stays a query value.
    ("/api/sessions?next=/../admin", "/api/sessions", [("next", "/../admin")]),
    ("/api/gallery/a/../b", "/api/gallery/b", []),
]


@pytest.mark.parametrize("raw,expected_path,expected_query", LEGIT_PATHS)
def test_orw1613_legit_paths_still_pass(recorder, raw, expected_path, expected_query):
    result = _call(raw)
    assert result.get("exit_code") == 0, result
    assert len(recorder) == 1
    _method, url, kw = recorder[0]
    requested = httpx.URL(url)
    # The server routes the decoded path: it must equal the checked canonical path.
    assert unquote(requested.path) == expected_path
    params = kw.get("params")
    assert list(params or []) == expected_query


def test_orw1613_embedded_query_merges_with_query_arg(recorder):
    result = _call("/api/sessions?limit=5", query={"offset": "10"})
    assert result.get("exit_code") == 0, result
    assert recorder[0][2]["params"] == [("limit", "5"), ("offset", "10")]


def test_orw1613_requested_path_is_never_under_a_blocked_prefix(recorder):
    # Whatever app_api accepts, the path the server will route is not blocked.
    probes = [p.values[0] for p in BYPASS_PATHS] + [r for r, _, _ in LEGIT_PATHS]
    for raw in probes:
        _call(raw)
    for _method, url, _kw in recorder:
        routed = unquote(httpx.URL(url).path).lower()
        assert not any(routed.startswith(p) for p in ti._APP_API_BLOCKLIST_PREFIXES), url


def test_orw1613_edit_image_action_must_be_a_known_action(monkeypatch):
    # `action` is interpolated into the URL path, so it must be one of the enum.
    sent = []

    class _Client(_RecordingClient):
        # Record every way an outbound request can leave the client.
        async def request(self, method, url, **kw):
            sent.append((method, url))
            return _FakeResponse()

        async def get(self, url, **kw):
            return await self.request("GET", url, **kw)

        async def post(self, url, **kw):
            return await self.request("POST", url, **kw)

    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    monkeypatch.setattr(ti, "in_process_client", _Client, raising=False)
    result = asyncio.run(ti.do_edit_image(json.dumps({"image_id": "img-1", "action": "../admin/users"})))
    assert result.get("exit_code") == 1, result
    assert sent == []
    # Control: a known action does reach the recorder, so the empty log above means nothing was sent.
    asyncio.run(ti.do_edit_image(json.dumps({"image_id": "img-1", "action": "upscale"})))
    assert [m for m, _ in sent] == ["POST"]
