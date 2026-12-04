"""ORW-1472: the request limit that never turns finished work into an error.

The old limit (``_RequestTimeoutMiddleware`` in app.py) was ``wait_for(call_next(request), 45)`` on
Starlette's ``BaseHTTPMiddleware``. ``call_next`` runs the handler in the *outer* task group, so the
timeout cancels only the wait for the first response message: the handler keeps running to its end,
its real answer goes into a closed stream and is thrown away, and the player is told 504 for work
that succeeded (measured on starlette 1.2.1 and uvicorn: the 504 arrives at the limit, the handler
finishes seconds later). A client that retries on the 504 then does the work, and any spend, twice.

This pure-ASGI middleware replaces it:

* The handler runs as its own task. Until the limit passes with no response started, nothing is
  different: the answer is relayed live (streaming included, nothing buffered beyond a copy for repeats).
* At the limit the request is answered ``202`` with ``X-Orwell-Pending: <token>`` and the handler is
  NOT cancelled. Its finished answer is held (``RESULT_TTL_S``) and ``GET /api/request-result/<token>``
  hands it over, byte for byte (status, headers, body). The page's fetch wrapper
  (static/js/orwellPendingResult.js) polls it, so the caller gets the real answer, once.
* The overrun is recorded (``record_soft_failure``) with the route named.
* A handler that never ends is stopped at ``ceiling`` seconds (a real cancel, where the code is
  awaiting), recorded with what happened, and the poll answers the truth (504, ``failed``), with
  ``retry_safe`` saying whether repeating the request is safe.
* A request carrying ``X-Orwell-Request-Id`` is single-flight per (user, method, path, id): a repeat
  joins the run in flight or gets the held answer; the handler does not run a second time. A run that
  failed (5xx, hang, crash) is released, so a repeat really retries.

Nothing here reads a request or response body for meaning; bodies are relayed as bytes.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from src.log_rings import record_soft_failure

logger = logging.getLogger(__name__)

POLL_PREFIX = "/api/request-result/"
RID_HEADER = b"x-orwell-request-id"
PENDING_HEADER = "X-Orwell-Pending"
_RID_RE = re.compile(r"^[A-Za-z0-9._:\-]{8,64}$")
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

RESULT_TTL_S = 600.0            # a finished answer is held this long for pickup / repeats
RESULT_BODY_CAP = 8 * 1024 * 1024   # larger answers are relayed live but cannot be held
PREREAD_BODY_CAP = 1024 * 1024  # request bodies up to this are read before the handler starts, so a detached handler never reads a closed connection
MAX_JOBS = 256
POLL_HOLD_S = 15.0              # one poll waits this long for the answer before saying "still working"

Send = Callable[[dict], Awaitable[None]]
Receive = Callable[[], Awaitable[dict]]


class _Job:
    __slots__ = ("token", "owner", "key", "route", "method", "started", "messages", "size", "overflow",
                 "ready", "finished", "detached", "detach_event", "live_send", "state", "status", "fail_status",
                 "error", "retry_safe", "reusable", "finished_at", "exc", "task", "watchdog", "stored_at")

    def __init__(self, owner: str, key: Optional[tuple], route: str, method: str):
        self.token: Optional[str] = None
        self.owner = owner
        self.key = key
        self.route = route
        self.method = method
        self.started = time.monotonic()
        self.messages: List[dict] = []
        self.size = 0
        self.overflow = False
        self.ready = asyncio.Event()        # set when the response has started or the run has ended
        self.finished = asyncio.Event()
        self.detached = False               # the request was answered 202; the answer waits for pickup
        self.detach_event = asyncio.Event()
        self.live_send: Optional[Send] = None
        self.state = "running"              # running | done | failed
        self.status: Optional[int] = None
        self.fail_status = 500
        self.error = ""
        self.retry_safe = False
        self.reusable = False
        self.finished_at: Optional[float] = None
        self.exc: Optional[BaseException] = None
        self.task: Optional[asyncio.Task] = None
        self.watchdog: Optional[asyncio.Task] = None
        self.stored_at = 0.0


def _json_response(status: int, payload: dict, extra: Optional[List[Tuple[bytes, bytes]]] = None) -> Tuple[dict, dict]:
    body = json.dumps(payload).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
               (b"cache-control", b"no-store"), (b"x-content-type-options", b"nosniff")]
    headers.extend(extra or [])
    return ({"type": "http.response.start", "status": status, "headers": headers},
            {"type": "http.response.body", "body": body, "more_body": False})


class RequestLimitMiddleware:
    """See the module docstring. ``limit`` is the old REQUEST_HARD_TIMEOUT (seconds to a started answer)."""

    def __init__(self, app, *, limit: float = 45.0, ceiling: float = 600.0, exempt_prefixes: Tuple[str, ...] = (),
                 retry_safe_paths: Tuple[str, ...] = (), result_ttl: float = RESULT_TTL_S,
                 poll_hold: float = POLL_HOLD_S, body_cap: int = RESULT_BODY_CAP):
        self.app = app
        self.limit = float(limit)
        self.ceiling = float(ceiling)
        self.exempt_prefixes = tuple(exempt_prefixes)
        self.retry_safe_paths = frozenset(retry_safe_paths)
        self.result_ttl = float(result_ttl)
        self.poll_hold = float(poll_hold)
        self.body_cap = int(body_cap)
        self.by_token: Dict[str, _Job] = {}
        self.by_key: Dict[tuple, _Job] = {}
        self._last_sweep = 0.0

    # ----------------------------------------------------------------- entry
    async def __call__(self, scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path") or ""
        if path.startswith(POLL_PREFIX):
            await self._poll(scope, send, path[len(POLL_PREFIX):].strip("/"))
            return
        if any(path.startswith(p) for p in self.exempt_prefixes):
            await self.app(scope, receive, send)
            return
        method = scope.get("method", "GET").upper()
        self._sweep()
        owner = self._owner(scope)
        rid = self._rid(scope)
        key = None
        if rid and method not in _SAFE_METHODS:
            key = (owner, method, path + "?" + (scope.get("query_string") or b"").decode("latin-1"), rid)
        job = self.by_key.get(key) if key else None
        if job is not None and not job.reusable and job.state != "running":
            self.by_key.pop(key, None)   # a failed run is released: a repeat really retries
            job = None
        if job is not None:
            await self._attach_joiner(job, send)
            return
        body_msgs = await self._preread(scope, receive)
        if body_msgs is None:
            return   # the client went away before the body arrived; nothing was started
        job = _Job(owner, key, f"{method} {path}", method)
        if key:
            self.by_key[key] = job
        job.task = asyncio.ensure_future(self._drive(job, scope, receive, body_msgs))
        await self._attach_original(job, scope, send)

    # ------------------------------------------------------------ identity
    @staticmethod
    def _owner(scope) -> str:
        """Who may collect a held answer: the authenticated user (set by AuthMiddleware into scope state), else the client address."""
        st = scope.get("state") or {}
        try:
            user = st.get("current_user") if isinstance(st, dict) else getattr(st, "current_user", None)
            tok = st.get("api_token_id") if isinstance(st, dict) else getattr(st, "api_token_id", None)
        except Exception as e:  # failsoft-ok: owner falls back to the client address below
            logger.debug("[orwell] request-limit owner lookup failed: %s", e)
            user = tok = None
        if user:
            return f"u:{user}:{tok or ''}"
        client = scope.get("client")
        return "ip:" + (client[0] if client else "")

    @staticmethod
    def _rid(scope) -> Optional[str]:
        for k, v in scope.get("headers") or []:
            if k == RID_HEADER:
                s = v.decode("latin-1").strip()
                return s if _RID_RE.match(s) else None
        return None

    # ---------------------------------------------------------- the handler
    async def _preread(self, scope, receive: Receive) -> Optional[List[dict]]:
        """Read a small request body up front so a handler that outlives the connection still has its input. Larger or unsized bodies stream live."""
        if scope.get("method", "GET").upper() in _SAFE_METHODS:
            return []
        length = None
        for k, v in scope.get("headers") or []:
            if k == b"content-length":
                try:
                    length = int(v)
                except ValueError:
                    length = None
        if length is None or length > PREREAD_BODY_CAP:
            return []
        msgs: List[dict] = []
        while True:
            m = await receive()
            if m["type"] == "http.disconnect":
                return None
            msgs.append(m)
            if not m.get("more_body", False):
                return msgs

    async def _drive(self, job: _Job, scope, real_receive: Receive, body_msgs: List[dict]) -> None:
        pending = list(body_msgs)

        async def app_receive() -> dict:
            if pending:
                return pending.pop(0)
            if job.detached:
                await job.finished.wait()
                return {"type": "http.disconnect"}
            # Live: the real connection (so a streaming handler still sees a real disconnect), until the request is detached.
            recv = asyncio.ensure_future(real_receive())
            det = asyncio.ensure_future(job.detach_event.wait())
            try:
                done, _ = await asyncio.wait({recv, det}, return_when=asyncio.FIRST_COMPLETED)
                if recv in done:
                    return recv.result()
                await job.finished.wait()
                return {"type": "http.disconnect"}
            finally:
                recv.cancel()
                det.cancel()

        async def app_send(msg: dict) -> None:
            self._store(job, msg)
            if msg["type"] == "http.response.start":
                job.status = int(msg.get("status", 200))
                job.ready.set()
            live = job.live_send
            if live is not None:
                await live(msg)

        try:
            await self.app(scope, app_receive, app_send)
        except asyncio.CancelledError:
            self._fail(job, 504, "the request was stopped before it finished", retry_safe=False)
            raise
        except Exception as exc:
            job.exc = exc   # a request still waiting re-raises it (ServerErrorMiddleware logs it, as it always did)
            if job.detached:   # nobody is waiting: record it now, and the poll reports it
                record_soft_failure("request:handler-failed", exc, corrected=None, route=job.route,
                                    elapsed_s=round(time.monotonic() - job.started, 1))
            self._fail(job, 500, f"the server failed while handling it ({type(exc).__name__})", exc=exc, record=False)
        else:
            self._complete(job)

    def _store(self, job: _Job, msg: dict) -> None:
        job.size += len(msg.get("body") or b"")
        if job.size > self.body_cap and not job.overflow:
            job.overflow = True
            job.reusable = False
        if job.overflow:
            if job.detached:
                job.messages.clear()   # nobody has been given any of it and it cannot be held: _complete says so
                return
            if job.live_send is not None:
                return                 # already being relayed live; only the held copy is given up
        job.messages.append(msg)       # before the waiting request attaches, everything is kept so it can relay all of it

    def _complete(self, job: _Job) -> None:
        if job.finished.is_set():
            return
        if job.status is None:
            self._fail(job, 502, "the handler ended without an answer", retry_safe=False)
            return
        if job.overflow and job.live_send is None:
            self._fail(job, 502, "the work finished but its answer was too large to hold; reload to see the result", retry_safe=False)
            return
        job.state = "done"
        job.reusable = bool(job.key) and job.status < 500 and not job.overflow
        self._mark_finished(job)

    def _fail(self, job: _Job, status: int, error: str, *, retry_safe: bool = False, exc: Optional[BaseException] = None,
              anomaly: str = "request:handler-failed", record: bool = True) -> None:
        if job.finished.is_set():
            return
        job.state = "failed"
        job.fail_status = status
        job.error = error
        job.retry_safe = retry_safe
        job.reusable = False
        if job.detached and record:
            record_soft_failure(anomaly, exc if exc is not None else error,
                                corrected=None, route=job.route, elapsed_s=round(time.monotonic() - job.started, 1),
                                what=error)
        self._mark_finished(job)

    def _mark_finished(self, job: _Job) -> None:
        job.finished_at = time.monotonic()
        job.ready.set()
        job.finished.set()
        if job.watchdog is not None and not job.watchdog.done():
            job.watchdog.cancel()
        if job.key and not job.reusable:
            self.by_key.pop(job.key, None)

    # ------------------------------------------------------ the first caller
    async def _attach_original(self, job: _Job, scope, send: Send) -> None:
        try:
            await asyncio.wait_for(job.ready.wait(), timeout=self.limit)
        except asyncio.TimeoutError:
            await self._detach(job, send)
            return
        if job.status is None:   # the run ended without starting an answer
            if job.exc is not None:
                raise job.exc   # the same path an unhandled handler error always took (ServerErrorMiddleware logs it)
            await self._send_failed(job, send)
            return
        # Answer started in time: relay it live, then follow the rest to its end.
        sent = 0
        while sent < len(job.messages):
            await send(job.messages[sent])
            sent += 1
        job.live_send = send
        await job.finished.wait()
        if job.exc is not None:
            raise job.exc

    async def _detach(self, job: _Job, send: Send) -> None:
        elapsed = time.monotonic() - job.started
        if not job.detached:
            job.detached = True
            job.detach_event.set()
            job.token = secrets.token_urlsafe(24)
            self.by_token[job.token] = job
            record_soft_failure("request:over-limit", f"no answer within {self.limit:g}s; the handler was not cancelled",
                                corrected="the finished answer is held for pickup (202 + poll)", route=job.route,
                                elapsed_s=round(elapsed, 1))
            job.watchdog = asyncio.ensure_future(self._watch(job))
        await self._send_pending(job, send)

    async def _watch(self, job: _Job) -> None:
        """A handler that never ends is stopped here, recorded, and the poll tells the truth."""
        try:
            await asyncio.sleep(max(0.0, self.ceiling - (time.monotonic() - job.started)))
        except asyncio.CancelledError:
            return
        if job.finished.is_set():
            return
        safe = job.method in _SAFE_METHODS or (job.route.split(" ", 1)[-1] in self.retry_safe_paths)
        self._fail(job, 504, f"it did not finish within {self.ceiling:g}s and was stopped", retry_safe=safe,
                   anomaly="request:handler-hung")
        if job.task is not None and not job.task.done():
            job.task.cancel()   # a real cancel where the handler is awaiting; a blocking thread cannot be interrupted, only abandoned

    # -------------------------------------------------------- a later caller
    async def _attach_joiner(self, job: _Job, send: Send) -> None:
        """A repeat of a request already run (or running): never a second handler run."""
        if not job.finished.is_set():
            try:
                await asyncio.wait_for(job.finished.wait(), timeout=self.limit)
            except asyncio.TimeoutError:
                if job.token is None:   # in flight and answered live to its first caller: expose a token so the repeat can collect it
                    job.token = secrets.token_urlsafe(24)
                    self.by_token[job.token] = job
                await self._send_pending(job, send)
                return
        if job.state == "failed":
            await self._send_failed(job, send)
        else:
            await self._replay(job, send)

    # ----------------------------------------------------------------- poll
    async def _poll(self, scope, send: Send, token: str) -> None:
        if scope.get("method", "GET").upper() != "GET":
            start, body = _json_response(405, {"detail": "GET only"})
            await send(start)
            await send(body)
            return
        self._sweep()
        job = self.by_token.get(token)
        if job is None or job.owner != self._owner(scope):
            start, body = _json_response(404, {"detail": "unknown or expired result", "gone": True})
            await send(start)
            await send(body)
            return
        if not job.finished.is_set():
            try:
                await asyncio.wait_for(job.finished.wait(), timeout=self.poll_hold)
            except asyncio.TimeoutError:
                await self._send_pending(job, send)
                return
        if job.state == "failed":
            await self._send_failed(job, send)
        else:
            await self._replay(job, send)

    # --------------------------------------------------------------- answers
    async def _send_pending(self, job: _Job, send: Send) -> None:
        start, body = _json_response(
            202,
            {"pending": True, "detail": "still working; the finished answer will be held for you",
             "token": job.token, "poll": POLL_PREFIX + (job.token or ""), "route": job.route},
            [(PENDING_HEADER.lower().encode(), (job.token or "").encode())])
        await send(start)
        await send(body)

    async def _send_failed(self, job: _Job, send: Send) -> None:
        start, body = _json_response(
            job.fail_status,
            {"failed": True, "detail": job.error or "the request failed", "retry_safe": bool(job.retry_safe), "route": job.route})
        await send(start)
        await send(body)

    async def _replay(self, job: _Job, send: Send) -> None:
        if not job.messages:
            start, body = _json_response(409, {"failed": True, "detail": "the work finished but its answer is no longer held; reload to see the result",
                                               "retry_safe": False, "route": job.route})
            await send(start)
            await send(body)
            return
        for m in job.messages:
            await send(m)

    # ---------------------------------------------------------------- upkeep
    def _sweep(self) -> None:
        now = time.monotonic()
        if now - self._last_sweep < 15.0 and len(self.by_token) + len(self.by_key) <= MAX_JOBS:
            return
        self._last_sweep = now
        for table in (self.by_token, self.by_key):
            for k in [k for k, j in table.items() if j.finished_at is not None and now - j.finished_at > self.result_ttl]:
                table.pop(k, None)
        over = len(self.by_token) + len(self.by_key) - MAX_JOBS
        if over > 0:   # a flood: drop the oldest finished answers first (running work is never dropped)
            done = sorted((j for j in list(self.by_token.values()) + list(self.by_key.values()) if j.finished_at is not None),
                          key=lambda j: j.finished_at)
            for j in done[:over]:
                if j.token:
                    self.by_token.pop(j.token, None)
                if j.key:
                    self.by_key.pop(j.key, None)
