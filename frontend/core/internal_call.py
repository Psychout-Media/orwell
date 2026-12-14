"""ORW-179: the tool layer calls this app's own routes IN PROCESS, never over the network.

Before, the agent tools (cookbook, model serve, research, the generic ``app_api`` tool) and two
background helpers looped back over HTTP to 127.0.0.1 carrying a process-wide token header
(``X-Orwell-Internal-Token``) plus an "act as this user" header (``X-Orwell-Owner``). Anything that
could send those two headers to the port was the agent, admin included.

Now they dispatch the FastAPI app directly through an in-process ASGI transport. The mark that the
call comes from inside the process is an object placed in the ASGI ``scope`` under a private key: a
network request cannot carry it (uvicorn builds the scope from the socket, and no header or body
reaches a scope key), so there is no secret to leak and no header to forge.

Fail closed: the game build drops every vertical that used this path (cookbook, model serving,
research, scheduled actions, ``app_api``), so under ``game_build_enabled()`` the client refuses to
be built and :func:`in_process_caller` reports no caller even if the scope mark were present.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

import httpx

# The private scope key. Only this module writes it.
_SCOPE_KEY = "orwell.in_process_caller"

logger = logging.getLogger(__name__)

_app = None


class InProcessRefused(RuntimeError):
    """The in-process path is not available (game build, or the app is not bound yet)."""


class InProcessCaller:
    """The mark an in-process call carries. ``owner`` is the account the tool acts for (or None)."""

    __slots__ = ("owner",)

    def __init__(self, owner: Optional[str]):
        self.owner = owner

    def __repr__(self) -> str:  # never the owner: keep account names out of any log line
        return "InProcessCaller()"


def bind_app(app) -> None:
    """Called once by app.py with the FastAPI app the in-process client dispatches to."""
    global _app
    _app = app


def _allowed() -> bool:
    try:
        from src.settings import game_build_enabled
        return not game_build_enabled()
    except Exception:  # cannot tell which build this is: refuse
        return False


def in_process_caller(request) -> Optional[InProcessCaller]:
    """The caller mark of an in-process call, or None. Always None in the game build."""
    if not _allowed():
        return None
    try:
        mark = request.scope.get(_SCOPE_KEY)
    except Exception:
        return None
    return mark if isinstance(mark, InProcessCaller) else None


# How long a state-changing route may finish after its caller stopped waiting, before it is cancelled.
SHIELD_GRACE_S = 30.0


class _TimedASGITransport(httpx.ASGITransport):
    """httpx.ASGITransport does not apply the client timeout; this one bounds the CALLER's wait for the whole call.

    A state-changing call (anything but GET/HEAD/OPTIONS) is shielded: over HTTP the server kept running a request after the client gave up, so
    a route that writes state or launches a process is not cancelled half-done just because the tool stopped waiting. It gets SHIELD_GRACE_S to
    finish, then it is cancelled, so a route that never ends cannot pile up. A read (GET) is NOT shielded: httpx's in-process transport only
    sees a disconnect after the response ends, so a streaming GET (a chat event stream) would otherwise run on after its caller left."""

    def __init__(self, *, timeout: float, **kw):
        super().__init__(**kw)
        self._timeout = timeout

    async def handle_async_request(self, request):
        coro = super().handle_async_request(request)
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return await asyncio.wait_for(coro, self._timeout)
        task = asyncio.ensure_future(coro)
        try:
            return await asyncio.wait_for(asyncio.shield(task), self._timeout)
        except BaseException:
            if not task.done():
                task.add_done_callback(lambda t: t.cancelled() or t.exception())   # a late failure is read, never "never retrieved"
                asyncio.get_running_loop().call_later(SHIELD_GRACE_S, task.cancel)
            raise


def in_process_client(owner: Optional[str] = None, timeout: float = 30.0, *, system: bool = False) -> httpx.AsyncClient:
    """An httpx client whose requests run this app's routes in process, marked as the tool layer.

    ORW-1615, fail closed: the call names the account it acts for (`owner`), or says it is system-level (`system=True`: a server
    background job with no account, or a single-user build with no accounts). An empty or missing owner without that marker is
    refused: no owner is admin-equivalent, so a caller that lost its owner must not silently become an admin.

    Raises :class:`InProcessRefused` in the game build, before the app is bound, or when neither an owner nor `system=True` is given."""
    if not _allowed():
        raise InProcessRefused("in-process tool calls are not available in the game build")
    app = _app
    if app is None:
        raise InProcessRefused("the app is not bound for in-process calls")
    who = (owner or "").strip() if isinstance(owner, str) else ""
    if not who and not system:
        raise InProcessRefused("an in-process tool call names the account it acts for, or says it is system-level")
    mark = InProcessCaller(None if system else who)

    async def _marked(scope, receive, send):
        if scope.get("type") == "http":
            scope = dict(scope)
            scope[_SCOPE_KEY] = mark
        try:
            await app(scope, receive, send)
        except Exception as e:   # raise_app_exceptions=False turns this into a 500; keep it in the log (type, method, path: no query, no body, no owner)
            logger.error("in-process tool call failed: %s on %s %s", type(e).__name__, scope.get("method", "?"), scope.get("path", "?"))
            raise

    from core.constants import internal_api_base
    return httpx.AsyncClient(transport=_TimedASGITransport(app=_marked, timeout=timeout, raise_app_exceptions=False),
                             base_url=internal_api_base(), timeout=timeout)
