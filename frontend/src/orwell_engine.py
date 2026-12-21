"""Thin async client for the orwell engine's permissioned MCP HTTP API.

The front-end consumes ONLY what these Vault-free player-channel tools return; it
never reaches the engine's Vault (the Vault Wall is enforced structurally on the
engine side, not here). Endpoint comes from ``ORWELL_ENGINE_MCP_URL``.
"""
import asyncio
import logging
import os
import re
import time

import httpx

from src import engine_read_cache
# ORW-1536: modules the per-call path imports lazily inside functions; imported here so the first tool call does not pay a cold import on the event loop.
from src import orwell_recent_seasons, orwell_roster_guard, shadow_extract  # noqa: F401

logger = logging.getLogger(__name__)

# ORWELL_* are primary; BBAI_* are kept as silent deprecated fallbacks so a pre-rename .env
# keeps working.
ENGINE_URL = (
    os.environ.get("ORWELL_ENGINE_MCP_URL")
    or os.environ.get("BBAI_ENGINE_MCP_URL")
    or "http://127.0.0.1:8765"
)
_TIMEOUT = float(
    os.environ.get("ORWELL_ENGINE_TIMEOUT")
    or os.environ.get("BBAI_ENGINE_TIMEOUT")
    or "30"
)
# C18/audit F8: the FRAMING reads (game state + the moment prompt) run on EVERY chat turn —
# a hung engine must fail the frame in seconds (the fallback prompt takes over), never stall
# the player's turn for the full default timeout.
_FRAMING_TIMEOUT = float(os.environ.get("ORWELL_ENGINE_FRAMING_TIMEOUT") or "3")

# The HUD POLLERS (the /state read every panel shares, the cast roster) are NOT chat-blocking, so
# they tolerate a busier engine than the tight frame: a portrait/cast-generation run or a heavy
# commit can briefly push a state read past 3s. Give the pollers a wider-but-still-bounded timeout
# so a transient busy queue logs a blip / serves last-good, instead of 502-ing on every poll.
# (Prod bundle 2026-06-22 showed /state ReadTimeouts at the 3s framing bound during a casting-load
# spike — the /state route was using the framing default instead of a poller bound.)
_POLL_TIMEOUT = float(os.environ.get("ORWELL_ENGINE_POLL_TIMEOUT") or "8")


def _engine_token() -> str | None:
    """The shared secret the engine enforces when ORWELL_ENGINE_TOKEN is set (B67/ops A1).
    Read at call time (not import time) so tests and live env changes take effect."""
    return os.environ.get("ORWELL_ENGINE_TOKEN") or os.environ.get("BBAI_ENGINE_TOKEN") or None


def _engine_admin_token() -> str | None:
    """Audit E27: the SEPARATE admin/God-Mode secret. When the engine has ORWELL_ENGINE_ADMIN_TOKEN
    set, /admin/* refuses the player token — admin calls must present this one. Falls back to the
    shared token when no admin secret is configured (single-token back-compat)."""
    return os.environ.get("ORWELL_ENGINE_ADMIN_TOKEN") or _engine_token()


def _user_headers(user: str | None, admin: bool = False) -> dict:
    # The front-end is the trusted auth tier (0021): it ASSERTS the authenticated user, and the
    # engine routes the call into that user's isolated sandbox.
    #
    # B67/ops A2: an ANONYMOUS caller sends NO user header. Single-tenant engines default the
    # missing header to "default" server-side (behavior unchanged); under ORWELL_ENGINE_MULTIUSER
    # the engine refuses it (400) instead of silently collapsing anonymous sessions into one
    # shared sandbox. The authenticated-user path is untouched.
    headers: dict = {}
    if user:
        headers["X-Orwell-User"] = user
    token = _engine_admin_token() if admin else _engine_token()
    if token:
        # B67/ops A1: the engine enforces this token on every tool route; without sending it the
        # documented auth-on config 401'd every call and bricked the game. Admin calls send the
        # E27 admin secret (the engine refuses the player token on /admin/*).
        headers["Authorization"] = f"Bearer {token}"
    return headers


_TURN_REFUSED_PLAYER_NOTE = (
    " [PRODUCTION NOTE, not for the player: the game's integrity check REFUSED this beat and changed nothing, so the beat has NOT happened. Do not narrate any result, vote, "
    "morning or next scene, and do not retry this call. Tell the player in ONE short out-of-character line that the game could not move on from here and that the operator has been told.]"
)


class EngineToolError(RuntimeError):
    """The engine RESPONDED with a structured error — it is reachable and answered. Distinct from a
    transport outage (connection refused / timeout / proxy 5xx), which propagates as httpx's own
    ``RequestError``/``HTTPStatusError`` so callers can tell "the engine said no" apart from "the
    engine is down". ``no_game`` flags the engine's intentional "no active game for this user" reply
    (the knownUser guard) — a NORMAL pre-game state the caller should treat as ``started: False``.
    ``transient`` flags an EMPTY 200 body (no ``result`` and no structured ``error``) — the engine
    answered oddly mid-restart, so the retry loop SHOULD give it another try (Issue 1)."""

    def __init__(self, message: str, status: int | None = None, transient: bool = False,
                 code: str | None = None, beat_seq: int | None = None, board: dict | None = None):
        super().__init__(message)
        self.status = status
        self.no_game = "no active game" in (message or "").lower()
        self.transient = transient
        # 0065 Part A / audit A-S5: the engine's STRUCTURED error fields, when present. A 409
        # `stale-beat` carries `code:"stale-beat"`, the current `beatSeq`, and the Vault-free `board`
        # (HttpMcpServer.send). Surfacing them lets the stale-beat reconcile key off a stable machine
        # code + numeric beatSeq instead of parsing the human-readable message (no wording-drift risk).
        self.code = code
        self.beat_seq = beat_seq
        self.board = board


class EngineTurnRefused(EngineToolError):
    """ORW-321: the engine's fail-closed INTEGRITY CHECKPOINT refused the turn (HTTP 409 `code: "turn-refused"`): state unchanged, the beat did not happen. Carries the fault KINDS and the NAME of the
    first failing invariant (field names only, never content). Never a model stall and never a transport outage: it must raise a RED operator signal and give the player an honest line."""

    def __init__(self, message: str, status: int | None = 409, kinds=None, invariant: str | None = None):
        super().__init__(message + _TURN_REFUSED_PLAYER_NOTE, status=status, code="turn-refused")
        self.kinds = list(kinds or [])
        self.invariant = invariant



# --- last-error tracking: VISIBLE error reporting for "engine up but erroring" -----------------
# Every failed engine call records here; the next successful call clears it. /api/orwell/health
# surfaces it (recency-gated), so the front-end banner can report a TECHNICAL problem (a failing
# tool, a corrupt-save 500) even while the engine process itself is reachable — not only a hard
# outage. Process-local on purpose: it describes THIS front-end's view of the engine right now.
_LAST_ERROR: dict | None = None
_LAST_ERROR_TTL_S = 90.0


def _record_error(tool: str, kind: str, message: str) -> None:
    global _LAST_ERROR
    _LAST_ERROR = {"ts": time.time(), "tool": tool, "kind": kind, "error": message}


def _clear_error() -> None:
    global _LAST_ERROR
    _LAST_ERROR = None


# ORW-321 - integrity-checkpoint refusals are NEVER silent. A refused turn is not a model stall and not an outage: the engine answered "no, that beat would have broken an invariant". It is held
# per user (persists until a later mutating call SUCCEEDS), reaches the operator as a RED entry on the engine-health detail + the overseer log ring, and flags the current turn so the stall /
# anti-stale ladders do not climb against it.
_INTEGRITY_REFUSAL: dict = {}
_REFUSED_TURN: dict = {}
_MUTATING_OK_CLEARS = frozenset({"advanceGame", "submitDecision", "turnIn", "nap", "createCharacter", "noteMessage", "runCompetition", "settleWorld"})  # ORW-1247 (world first): settleWorld is a committing write like noteMessage


def _is_structured_nap_refusal(name: str, data) -> bool:
    """The engine answered a `nap` with ``{"ok": false, ...}``: refused, no state change."""
    return name == "nap" and isinstance(data, dict) and data.get("ok") is False


def _refusal_key(user) -> str:
    return user or "__anon__"


def note_integrity_refusal(user, tool: str, kinds, invariant) -> None:
    """Record (and escalate) one checkpoint refusal. Vault-free: kinds + an invariant NAME only. Never raises."""
    try:
        k = _refusal_key(user)
        prev = _INTEGRITY_REFUSAL.get(k) or {}
        _INTEGRITY_REFUSAL[k] = {
            "tool": tool, "kinds": list(kinds or []), "invariant": invariant,
            "count": int(prev.get("count", 0)) + 1, "first": prev.get("first") or time.time(), "last": time.time(),
        }
        _REFUSED_TURN[k] = True
        from src import log_rings as _rings
        _rings.record_overseer(
            "escalation", "integrity-refusal",
            f"the engine's integrity checkpoint refused {tool} (kinds={','.join(kinds or []) or '?'}, invariant={invariant or '?'}); state unchanged, the beat did not happen",
            lever="operator-red", ok=False, user=user)
    except Exception:  # failsoft-ok: recorder-self (the red signal must never hurt the call that raised it)
        pass


def integrity_refusal(user=None) -> dict | None:
    """The standing checkpoint refusal for `user`, or None. Cleared by the next successful mutating call."""
    r = _INTEGRITY_REFUSAL.get(_refusal_key(user))
    return dict(r) if r else None


def integrity_refusal_recent(user, ttl_s: float = 600.0) -> bool:
    """True while a checkpoint refusal for `user` is recent (default 10 min). While it holds, the FE's advance stall / force belts stand down: the engine would refuse again, so a nudge is noise, not a
    correction. The window expires on its own, so a later attempt (after an operator fix) goes through and a success clears the standing refusal."""
    r = _INTEGRITY_REFUSAL.get(_refusal_key(user))
    return bool(r) and (time.time() - float(r.get("last", 0))) <= ttl_s


def refused_this_turn(user) -> bool:
    """True when a checkpoint refusal happened since the last `clear_disclosure_turn` (the per-turn clear)."""
    return bool(_REFUSED_TURN.get(_refusal_key(user)))


def last_engine_error() -> dict | None:
    """The most recent engine problem if it is RECENT and not superseded by a success.
    ``kind`` is ``"unreachable"`` (transport) or ``"tool-error"`` (the engine answered with an
    error). The pre-game "no active game" refusal is a normal state and is never recorded."""
    e = _LAST_ERROR
    if e and (time.time() - e["ts"]) <= _LAST_ERROR_TTL_S:
        return e
    return None


# --- transient-failure retry + a brief "reconnecting" state (Issue 1) ----------------------------
# The engine is occasionally MOMENTARILY unreachable (a gateway 502/503 while it bounces, a refused
# connection mid-restart, a read timeout). Rather than surface that to the player as a hard outage on
# the first miss, a call retries a couple of times with short backoff. While a call is mid-retry the
# front-end is in a "reconnecting" state — the health banner can render a soft "reconnecting…" line
# instead of a red "engine unavailable", and clears it the moment a call succeeds.
_RETRY_ATTEMPTS = 2          # extra attempts after the first (so up to 3 tries total)
_RETRY_BACKOFF_S = 0.25      # base backoff; doubles each attempt (0.25s, 0.5s)
# Gateway/proxy statuses that mean "the engine is momentarily unreachable behind the proxy", NOT a
# real per-tool error (those carry a structured {"error": ...} body and become an EngineToolError).
_TRANSIENT_STATUSES = frozenset({502, 503, 504})
# ORW-404: the engine answers 503 {"code": "engine-restarting"} to NEW calls while it shuts down for a deploy.
# That 503 is sent BEFORE any state change, so re-sending even a non-idempotent tool is safe. A restart takes a
# few seconds (exit, boot, warm-up), far longer than the short blip retry above, so for THIS code only the call
# keeps retrying for up to ~20 s total, waiting the engine's Retry-After (capped) between tries. A call with a
# short timeout of its own (the framing / poll reads) never waits longer than that timeout: its budget is
# min(20 s, its timeout). Past the budget it falls through to the normal "unreachable" path.
_RESTART_WAIT_BUDGET_S = float(os.environ.get("ORWELL_ENGINE_RESTART_WAIT_S") or "20")
_RESTART_RETRY_AFTER_CAP_S = 3.0   # longest single wait between restart retries
_RESTART_RETRY_AFTER_DEFAULT_S = 1.0  # when the 503 carries no usable Retry-After
_NEVER_SENT_RETRY_S = 1.0  # ORW-404: pause between tries while the engine refuses connections (no Retry-After exists)
_monotonic = time.monotonic  # indirection so tests can drive a virtual clock
# ORW-404: "the engine is DOWN, not restarting". A restart is short: the engine answers its restarting 503, exits,
# boots and listens again within seconds. An OUTAGE is the engine not answering at all for longer than that. The
# rule is about ELAPSED TIME, not about which call noticed: `_ENGINE_UNREACHABLE_SINCE` is the monotonic time of
# the FIRST never-sent failure (refused / connect timeout) since the engine last answered anything, and ANY answer
# clears it (a successful call, a structured tool error, the restarting 503, a successful health probe). Once the
# engine has been unreachable for `_ENGINE_DOWN_AFTER_S` the outage is established: from then on a never-sent
# error gets only the short retry (calls fail fast instead of each waiting its full budget) and does not arm the
# "reconnecting" marker (the banner says down). Recovery needs no timer: the short retry still makes real
# attempts, and the first answer clears the state.
# - A short-budget call giving up (the 3 s framing read, the 8 s status poll) says nothing by itself: a 3 s read
#   that fails during a 6 s restart must not make the rest of the turn fail fast. Only the elapsed time counts.
# - A call that is ALREADY in its long wait when the outage becomes established finishes its own budget.
# - The evidence goes stale. If nothing tried the engine for `_ENGINE_UNREACHABLE_STALE_S` after the last refusal
#   (the player left, the page closed), nobody knows it stayed down, so the next refusal restarts the clock: a
#   refusal from hours ago must not make the first call of a new session fail fast inside a restart.
_ENGINE_DOWN_AFTER_S = float(os.environ.get("ORWELL_ENGINE_DOWN_AFTER_S") or "20")
_ENGINE_UNREACHABLE_STALE_S = 300.0
_ENGINE_UNREACHABLE_SINCE: float | None = None  # _monotonic() of the first never-sent failure since the last answer
_ENGINE_UNREACHABLE_LAST: float | None = None   # _monotonic() of the most recent never-sent failure


def _note_engine_unreachable() -> None:
    """A connection was never established. Keeps the FIRST such moment since the engine last answered, unless the
    previous refusal is so old that the unbroken outage is no longer known (then the clock restarts now)."""
    global _ENGINE_UNREACHABLE_SINCE, _ENGINE_UNREACHABLE_LAST
    now = _monotonic()
    stale = _ENGINE_UNREACHABLE_LAST is not None and now - _ENGINE_UNREACHABLE_LAST > _ENGINE_UNREACHABLE_STALE_S
    if _ENGINE_UNREACHABLE_SINCE is None or stale:
        _ENGINE_UNREACHABLE_SINCE = now
    _ENGINE_UNREACHABLE_LAST = now


def _clear_engine_down() -> None:
    """The engine answered something: it is listening, whatever it said."""
    global _ENGINE_UNREACHABLE_SINCE, _ENGINE_UNREACHABLE_LAST
    _ENGINE_UNREACHABLE_SINCE = None
    _ENGINE_UNREACHABLE_LAST = None


def _engine_down() -> bool:
    """True once the engine has not answered for `_ENGINE_DOWN_AFTER_S` since its first refused connection:
    a real outage, not a restart."""
    return _ENGINE_UNREACHABLE_SINCE is not None and _monotonic() - _ENGINE_UNREACHABLE_SINCE >= _ENGINE_DOWN_AFTER_S


def _restart_budget_s(timeout) -> float:
    """The long-wait budget for a call: a plain number timeout caps it; None or anything else (e.g. a structured
    httpx.Timeout) leaves the default budget."""
    if isinstance(timeout, (int, float)) and not isinstance(timeout, bool):
        return min(_RESTART_WAIT_BUDGET_S, timeout)
    return _RESTART_WAIT_BUDGET_S
_RECONNECTING_UNTIL = 0.0    # monotonic deadline; while now < this, a call is mid-retry
_RECONNECTING_FOR_S = 8.0    # how long the soft state lingers after the last retry began


def _mark_reconnecting() -> None:
    global _RECONNECTING_UNTIL
    _RECONNECTING_UNTIL = time.monotonic() + _RECONNECTING_FOR_S


def _clear_reconnecting() -> None:
    global _RECONNECTING_UNTIL
    _RECONNECTING_UNTIL = 0.0


def reconnecting() -> bool:
    """True while the client is retrying a momentarily-unreachable engine — a soft, brief state the
    health banner renders as "reconnecting…" instead of a hard outage. A success clears it."""
    return time.monotonic() < _RECONNECTING_UNTIL


def _restart_wait_s(exc: Exception) -> float | None:
    """For the engine's "restarting" 503 return how long to wait before retrying (its Retry-After, capped);
    None for anything else (every other error keeps the short retry)."""
    if not (isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 503):
        return None
    try:
        body = exc.response.json()
    except Exception:
        return None
    if not (isinstance(body, dict) and body.get("code") == "engine-restarting"):
        return None
    try:
        wait = float(exc.response.headers.get("retry-after", ""))
    except (TypeError, ValueError):
        wait = _RESTART_RETRY_AFTER_DEFAULT_S
    if wait != wait or wait <= 0:  # NaN / non-positive
        wait = _RESTART_RETRY_AFTER_DEFAULT_S
    return min(wait, _RESTART_RETRY_AFTER_CAP_S)


# ORW-404: errors that PROVE the request never reached the engine (the connection was never established),
# so re-sending is safe for ANY tool, mutating ones included. Deliberately NOT here: ReadError,
# RemoteProtocolError, ReadTimeout, WriteError, a reset mid-response - those can happen after the engine
# received (and maybe applied) the call, so they keep the short-blip retry exactly as before.
_NEVER_SENT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


def _long_wait_s(exc: Exception) -> float | None:
    """How long to wait before the next try of the LONG restart wait, or None if this error does not get it:
    the engine's restarting 503 (its Retry-After, capped) or a connection that was never established
    (a flat 1 s - the engine is down between exit and boot)."""
    wait = _restart_wait_s(exc)
    if wait is None and isinstance(exc, _NEVER_SENT_ERRORS):
        return _NEVER_SENT_RETRY_S
    return wait


def _is_transient(exc: Exception) -> bool:
    """Whether a failed attempt is worth retrying: a transport-level outage (connection refused, DNS,
    read/connect timeout), a gateway 5xx with no structured engine body, or an EMPTY 200 body. A
    structured EngineToolError is the engine ANSWERING (bad args, no active game) — never retried."""
    if isinstance(exc, EngineToolError):
        return bool(getattr(exc, "transient", False))  # only an empty/odd body retries
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in _TRANSIENT_STATUSES
    # httpx.TransportError covers ConnectError / ConnectTimeout / ReadTimeout / RemoteProtocolError…
    return isinstance(exc, (httpx.TransportError, httpx.TimeoutException))


# C18/audit F8: one shared AsyncClient (connection pooling) instead of a new client per call.
# Rebuilt if the constructor identity changes (tests monkeypatch httpx.AsyncClient) or the
# client was closed.
_client = None
_client_factory = None
_client_loop = None  # weakref to the loop `_client` was built on (N-5)
_other_loop_clients = None  # WeakKeyDictionary: loop -> (factory, client), for loops other than `_client_loop`
import threading as _threading
_other_loop_clients_lock = _threading.RLock()  # re-entrant: guards the primary-claim AND the other-loop cache in one critical section


def _shared_client():
    with _other_loop_clients_lock:
        return _shared_client_locked()


def _shared_client_locked():
    """The engine client for the CURRENT event loop (N-5): an httpx pool is bound to the loop that
    opened its sockets, and the FE runs many ``asyncio.run`` background tasks in worker threads —
    sharing one client across those loops strands keep-alive sockets (CLOSE-WAIT) and stalls the
    main loop's calls. The first loop keeps the module-global ``_client`` (tests rely on it); any
    other loop gets its own client."""
    global _client, _client_factory, _client_loop, _other_loop_clients
    import asyncio
    import weakref
    factory = httpx.AsyncClient
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    # A loop that already holds a LIVE client in the per-loop cache keeps it, whatever happens to the module-global primary
    # (its loop closing, another loop claiming it): the primary is only ever the FIRST loop's client, never a reason to
    # hand a loop a DIFFERENT client than the one it already has (that would split its keep-alive sockets across two pools).
    if loop is not None and _other_loop_clients is not None:
        _hit = _other_loop_clients.get(loop)  # (factory, client): an entry built by a DIFFERENT constructor is stale
        if _hit is not None and _hit[0] is factory and not getattr(_hit[1], "is_closed", False):
            return _hit[1]
    bound = _client_loop() if _client_loop is not None else None
    stale_loop = bound is None or (hasattr(bound, "is_closed") and bound.is_closed())
    if _client is None or _client_factory is not factory or getattr(_client, "is_closed", False) \
            or (_client_loop is not None and stale_loop):
        _client = factory(timeout=_TIMEOUT)
        _client_factory = factory
        _client_loop = weakref.ref(loop) if loop is not None else None
        return _client
    if loop is None or _client_loop is None or bound is loop:
        return _client
    with _other_loop_clients_lock:
        if _other_loop_clients is None:
            _other_loop_clients = weakref.WeakKeyDictionary()
        _e = _other_loop_clients.get(loop)
        c = _e[1] if (_e is not None and _e[0] is factory) else None
        if c is None or getattr(c, "is_closed", False):
            for _l in [l for l in list(_other_loop_clients.keys()) if l.is_closed()]:
                _other_loop_clients.pop(_l, None)  # a dead loop's client is never reusable
            c = factory(timeout=_TIMEOUT)
            _other_loop_clients[loop] = (factory, c)
        return c


async def aclose_loop_client() -> None:
    """Close + drop the engine client bound to the CURRENT running loop (end of a short-lived ``asyncio.run``)."""
    import asyncio
    global _client, _client_loop
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    c = None
    with _other_loop_clients_lock:
        if _other_loop_clients is not None:
            _pe = _other_loop_clients.pop(loop, None)
            c = _pe[1] if _pe is not None else None
    if c is None and _client_loop is not None and _client_loop() is loop and _client is not None:
        c, _client, _client_loop = _client, None, None
    if c is not None and not getattr(c, "is_closed", False):
        try:
            await c.aclose()
        except Exception:  # failsoft-ok: best-effort cleanup
            pass


async def _post_tool_once(path: str, name: str, args: dict | None, user: str | None, timeout: float | None) -> dict:
    """ONE attempt at a tool call. Raises :class:`EngineToolError` for a structured engine answer
    (bad args / no active game), or httpx's own transport/HTTPStatus error for a genuine outage —
    exactly the distinctions :func:`_post_tool`'s retry loop and the framing layer rely on. This is
    the inner attempt; it does NOT record the visible health banner (the caller does, on the FINAL
    outcome) so a recovered transient blip never lingers as a recorded error."""
    url = ENGINE_URL.rstrip("/") + path
    client = _shared_client()
    r = await client.post(url, json={"name": name, "args": args or {}},
                          headers=_user_headers(user, admin=path.startswith("/admin")),
                          timeout=timeout if timeout is not None else _TIMEOUT)
    if r.status_code >= 400:
        err = None
        body = None
        try:
            body = r.json()
            err = body.get("error")
        except Exception:
            err, body = None, None
        # ORW-404: a 503 with code "engine-restarting" is the engine refusing NEW work while it shuts down
        # (nothing was applied). It is an OUTAGE, not an answer: fall through to raise_for_status so the
        # retry loop treats it like a refused connection mid-restart and never records a failed turn.
        restarting = r.status_code == 503 and isinstance(body, dict) and body.get("code") == "engine-restarting"
        if err is not None and not restarting:
            # audit A-S5: carry the engine's STRUCTURED fields (`code`/`beatSeq`/`board`) through so
            # the stale-beat reconcile keys off a stable machine code, not the message prose. Absent
            # fields ⇒ None ⇒ the existing message-marker fallback still applies (byte-identical).
            body = body if isinstance(body, dict) else {}
            if body.get("code") == "turn-refused":
                raise EngineTurnRefused(err, status=r.status_code, kinds=body.get("kinds"),
                                        invariant=body.get("invariant") if isinstance(body.get("invariant"), str) else None)
            _bseq = body.get("beatSeq")
            exc = EngineToolError(
                err, status=r.status_code,
                code=body.get("code"),
                beat_seq=_bseq if (isinstance(_bseq, int) and not isinstance(_bseq, bool)) else None,
                board=body.get("board") if isinstance(body.get("board"), dict) else None,
            )  # engine answered with a reason
            raise exc
        r.raise_for_status()  # no structured body → a transport/proxy failure (engine down)
    data = r.json()
    if "result" not in data:
        # A structured `error` is the engine ANSWERING (never retried); a body with NEITHER `result`
        # nor `error` is an EMPTY/odd reply (engine answered oddly mid-restart) → flag it transient so
        # the retry loop gives it another go.
        empty = "error" not in data
        raise EngineToolError(str(data.get("error", "engine call failed")), transient=empty)
    return data["result"]


#: ORW-439: a QUIET (diagnostic) call is bounded by its own timeout; this is the default when the caller gives none.
_QUIET_TIMEOUT_S = 2.0


async def _post_tool(path: str, name: str, args: dict | None, user: str | None, timeout: float | None = None, *, quiet: bool = False) -> dict:
    """POST one tool call to the engine; shared by the player and admin channels.

    Raises :class:`EngineToolError` when the engine answers with a structured ``{"error": ...}`` body
    (it is UP — e.g. bad args, or no active game). A genuine outage (no JSON error body, refused
    connection, timeout, gateway 5xx) propagates as httpx's own exception, so the framing layer can
    fail CLOSED on outages while treating "no active game" as an ordinary pre-game state.

    Issue 1 — RESILIENCE: a TRANSIENT outage (connection refused mid-restart, a gateway 502/503/504,
    a read timeout, an empty body) is RETRIED a couple of times with short backoff before it surfaces;
    while retrying, the client is in a brief "reconnecting" state (see :func:`reconnecting`). A
    structured EngineToolError (incl. the benign "no active game") is the engine answering and is
    NEVER retried. Failures are recorded for the visible health banner only on the FINAL outcome; a
    success clears both the recorded error and the reconnecting state.

    Latency guard (C18): a TIGHT-timeout framing call (the chat-blocking get_game_state /
    get_moment_prompt path, ≤ _FRAMING_TIMEOUT) must fail in seconds — so a *timeout* there is NOT
    retried (it would double an already-bounded wait). Fast-failing blips (refused connection, gateway
    5xx, empty body) still retry cheaply; the pollers (wider timeouts) retry every transient kind."""
    if quiet:
        # ORW-439: a diagnostic read. ONE attempt, bounded by its own timeout, then raise: no retry, no restart wait, no reconnecting
        # marker, no recorded/cleared banner error and no integrity-refusal bookkeeping - the player must never see an engine-error
        # banner for (or lose a real error to) a call made only to explain a counter.
        return await _post_tool_once(path, name, args, user, timeout if timeout is not None else _QUIET_TIMEOUT_S)
    # ORW-396: the status poll (gameStatus at the 8 s poll timeout) also never retries a TIMEOUT - 3 x 8 s would outlast the request middleware.
    # Other wider-timeout pollers keep retrying every transient kind.
    _tnum = timeout if isinstance(timeout, (int, float)) and not isinstance(timeout, bool) else None  # a structured httpx.Timeout is not comparable
    tight = _tnum is not None and (_tnum <= _FRAMING_TIMEOUT or (name == "gameStatus" and _tnum <= _POLL_TIMEOUT))
    last_exc: Exception | None = None
    started = _monotonic()
    # The budget bounds the WAITING between attempts; the last attempt can add up to one call timeout on top
    # (e.g. a ConnectTimeout against a host that drops packets), so the total can exceed the budget by one attempt.
    restart_budget = _restart_budget_s(timeout)
    long_waiting = False  # this call has begun its own long wait: it finishes its budget even if the outage becomes established meanwhile
    attempt = -1
    while True:
        attempt += 1
        try:
            data = await _post_tool_once(path, name, args, user, timeout)
        except Exception as e:
            last_exc = e
            # ORW-404: the engine is restarting (503 sent before any state change): ride it out, bounded by the
            # call's own time budget, and do NOT spend the short-blip attempts on it.
            # ORW-404: the same wait (one shared budget) for a connection that was never established: the engine is
            # DOWN between exit and boot, so calls are refused rather than answered 503.
            wait = _long_wait_s(e)
            never_sent = isinstance(e, _NEVER_SENT_ERRORS)
            if never_sent:
                _note_engine_unreachable()
            elif isinstance(e, EngineToolError) or (isinstance(e, httpx.HTTPStatusError) and (wait is not None or e.response.status_code not in _TRANSIENT_STATUSES)):
                # an ANSWER (a structured tool error, the recognized restarting 503, a non-gateway status): the engine is listening. A bare gateway 502/503/504 proves only that a proxy answered
                # (review of #2744), so it must not restart the outage clock of an established outage
                _clear_engine_down()
            if wait is not None and never_sent and not long_waiting and _engine_down():
                wait = None  # the outage is established: a refused connection fails fast (short retry below)
            if wait is not None:
                remaining = restart_budget - (_monotonic() - started)
                attempt -= 1
                if remaining > 0:
                    long_waiting = True
                    _mark_reconnecting()
                    await asyncio.sleep(min(wait, remaining))
                    continue
                attempt = _RETRY_ATTEMPTS  # budget spent: straight to the unreachable path below
                # Gave up. The banner must say down, not reconnecting, when this was a real outage or a call that
                # waited the whole restart budget. A SHORT-budget call giving up mid-restart leaves the marker to
                # its own expiry, so the banner does not flash red while the next call rides the restart out.
                if _engine_down() or restart_budget >= _RESTART_WAIT_BUDGET_S:
                    _clear_reconnecting()
            # A read/connect TIMEOUT on a tight framing call already waited its full budget — don't
            # retry it (the framing layer's fallback prompt takes over fast). Other transient kinds
            # (refused, 5xx, empty body) fail fast and are cheap to retry even on the framing path.
            timed_out = isinstance(e, httpx.TimeoutException)
            retryable = _is_transient(e) and not (tight and timed_out)
            if attempt < _RETRY_ATTEMPTS and retryable:
                # Momentary blip — note the soft reconnecting state and back off briefly before retry.
                # (A refused connection inside the down window is an outage, not a blip: do not re-arm the marker.)
                if not (never_sent and _engine_down()):
                    _mark_reconnecting()
                await asyncio.sleep(_RETRY_BACKOFF_S * (2 ** attempt))
                continue
            # Out of retries (or a non-transient failure): record the banner error and re-raise.
            if isinstance(e, EngineToolError):
                if isinstance(e, EngineTurnRefused):
                    note_integrity_refusal(user, name, e.kinds, e.invariant)
                if not e.no_game:  # the pre-game refusal is a normal state, not a problem
                    _record_error(name, "tool-error", f"{e} (HTTP {e.status})" if e.status else str(e))
                raise
            if isinstance(e, httpx.HTTPStatusError):
                _record_error(name, "unreachable", f"engine returned HTTP {e.response.status_code} with no error detail")
                raise
            _record_error(name, "unreachable", f"{type(e).__name__}: {e}")
            raise
        else:
            _clear_error()
            _clear_reconnecting()  # a success ends any reconnecting state
            _clear_engine_down()   # ... and the "unreachable since" stamp
            if name in _MUTATING_OK_CLEARS and not _is_structured_nap_refusal(name, data):  # review of #2737: a refused nap changed nothing, so it must not clear the standing red
                _INTEGRITY_REFUSAL.pop(_refusal_key(user), None)  # ORW-321: a mutating call went through - the standing red clears
            return data



# N-17: the engine DISCLOSURE levers. When one of these runs in a turn, a houseguest's first-person disclosure that turn is engine-backed (it came from a recorded decision); a confession
# with NO such call is the narrator inventing a secret. Per-user, cleared at each turn's framing (`clear_disclosure_turn`). Fail-soft bookkeeping only - never gates a call.
_DISCLOSURE_TOOLS = frozenset({"confide", "tradeSecret", "exposeSecret", "askJuror", "surfaceInformationTo"})
_DISCLOSURE_TURN: dict = {}


def _disclosure_key(user) -> str:
    return user or "__anon__"


def disclosure_this_turn(user) -> bool:
    """True if an engine disclosure lever ran for `user` since the last `clear_disclosure_turn`."""
    return bool(_DISCLOSURE_TURN.get(_disclosure_key(user)))


def clear_disclosure_turn(user) -> None:
    _DISCLOSURE_TURN.pop(_disclosure_key(user), None)
    _TELLS_TURN.pop(_disclosure_key(user), None)
    _REFUSED_TURN.pop(_refusal_key(user), None)


# A50: the engine's tells per houseguest NAME, captured from this turn's `npcVoice` results (only when the tells layer is on, i.e. the result carries a `tells` key; [] = calm).
# Per-user, cleared each turn with the disclosure bookkeeping. The faithfulness guard reads it; fail-soft bookkeeping only.
_TELLS_TURN: dict = {}


def tells_this_turn(user) -> dict:
    """{houseguest name -> [tell kinds]} for the NPCs voiced this turn with the tells layer on."""
    return dict(_TELLS_TURN.get(_disclosure_key(user)) or {})


def _note_tells(user, res) -> None:
    try:
        if isinstance(res, dict) and isinstance(res.get("tells"), list):
            name = ((res.get("houseguest") or {}).get("name") or "").strip()
            if name:
                kinds = [str(t.get("kind")) for t in res["tells"] if isinstance(t, dict) and t.get("kind")]
                _TELLS_TURN.setdefault(_disclosure_key(user), {})[name] = kinds
    except Exception:
        pass


# N-17 vs 0092: the engine can surface a secret to the player OFF the tool path (a confidant slip / gossip chain, inside the orchestrator tick), so no disclosure LEVER ran this turn yet the
# line the narrator voices is engine-backed. The engine leaves a Vault-free delivery marker on the state read (`surfacedToPlayer: {n, sourceId}` - a counter and a public id, never content);
# a CHANGE in it since the last turn exempts THIS turn only. Unseen user + a marker present ⇒ treated as new (permissive: a true confession is never dropped for want of a baseline).
_DELIVERY_SEEN: dict = {}


def note_engine_delivery(user, game_state) -> bool:
    """Call once per turn after `clear_disclosure_turn` with the turn's state read. True (and marks the turn as engine-backed) iff the delivery marker moved."""
    try:
        marker = game_state.get("surfacedToPlayer") if isinstance(game_state, dict) else None
        key = _disclosure_key(user)
        if not isinstance(marker, dict) or not isinstance(marker.get("n"), int):
            return False
        seen = _DELIVERY_SEEN.get(key, 0)
        _DELIVERY_SEEN[key] = marker["n"]
        if marker["n"] != seen:
            _DISCLOSURE_TURN[key] = True
            return True
    except Exception:
        pass
    return False


# ORW-167: per-user count of non-read engine calls (landed or failed: a write that timed out may still have been applied). Monotonic within the process; compared before and after a turn.
_MUTATION_COUNT: dict = {}


def mutation_count(user: str | None = None) -> int:
    return _MUTATION_COUNT.get(user or "", 0)


def _note_ledger_write(user: str | None, name: str, res, keyed: bool = False) -> None:
    """ORW-435: tell the sync ledger an FE-dispatched write landed (it decides whether it bumped beatSeq and whether it falls between turns)."""
    try:
        from src import orwell_sync_ledger as _led
        _led.note_engine_write(user, name, res, keyed=keyed)
    except Exception:  # failsoft-ok: ledger bookkeeping is observability-only; the write itself already succeeded
        pass


# ORW-1461: on 12-04, when cast authoring finished, every engine-backed GET (state, roster, status, health) waited ~1.4 s
# and all were released together, while routes that do not call the engine answered in 3-9 ms: the event loop was free,
# the wait was on the engine. Nothing named which engine call was slow, so a call slower than ENGINE_SLOW_MS now logs one
# warning with the tool name, its time and how many engine calls were in flight when it started (names and counts only).
ENGINE_SLOW_MS = 1000
_ENGINE_INFLIGHT = {"n": 0}


def _note_engine_time(name: str, started_with: int, ms: int, ok: bool) -> None:
    if ms >= ENGINE_SLOW_MS:
        logger.warning("[engine] slow call: %s took %d ms (%s; %d other engine call(s) in flight when it started)",
                       name, ms, "ok" if ok else "failed", started_with)


async def _call(name: str, args: dict | None = None, user: str | None = None, timeout: float | None = None, *, quiet: bool = False) -> dict:
    """G1b: every engine call flows through the I/O tap — what was written and
    what came back (or the failure) — feeding the /admin/status viewer.

    Issue #1870: knowledgeScopeManifest and sealedFromHouse carry the player's Vault manifest
    which includes NPC-only secret content (confides, gossip-diffused beliefs, off-screen
    surfacings). The full response MUST NOT be recorded in the god/God-Mode-readable io ring —
    we strip the payload to timing metadata only (the seal prevents the Vault leak through the
    I/O tap described in R-VLT-5: docs/audits/2026-07-22-full-repo-audit-backlog.md).
    """
    from src import shadow_extract as _shadow  # ORW-1299: inside a shadow scope an extractor's write is counted, never sent
    _shadowed = _shadow.intercept(name, args, user)
    if _shadowed is not None:
        return _shadowed
    import time as _t
    from src import log_rings as _rings
    t0 = _t.monotonic()
    res = None
    # ORW-1206 Fix B: a write whose text names someone outside this season's house is refused before it reaches the engine
    # (the engine checks the ids a write carries, not the names in its text). Raises UnknownHouseguestError; logged as a soft-fail.
    from src import orwell_roster_guard
    await orwell_roster_guard.check_write(name, args, user)
    if name not in engine_read_cache.PURE_READS:
        engine_read_cache.invalidate(user)  # ORW-166: a possible mutation starts - nothing cached for this user may be served or joined
    if name in _DISCLOSURE_TOOLS:
        _DISCLOSURE_TURN[_disclosure_key(user)] = True  # N-17: an engine disclosure was attempted this turn (set before the call so a mid-turn stream sees it)
    _started_with = _ENGINE_INFLIGHT["n"]
    _ENGINE_INFLIGHT["n"] += 1
    _ok = False
    try:
        try:
            res = await (_call_inner(name, args, user=user, timeout=timeout, quiet=True) if quiet
                         else _call_inner(name, args, user=user, timeout=timeout))
            _ok = True
            if name not in engine_read_cache.PURE_READS:
                # Deliberate trade-off (review of #2743): a write that TIMED OUT or failed client-side is NOT counted, although the engine may have applied it. Counting it would hide a real
                # dropped fold behind a write that never landed; not counting errs toward the louder alarm (a false `sync:dropped-fold` that the ORW-439 beatLog explanation then classifies).
                _note_ledger_write(user, name, res, keyed=bool(isinstance(args, dict) and args.get("idempotencyKey")))  # ORW-435: the seam every FE-owned player-channel write passes through (ORW-1608: `keyed` = the call carried an idempotencyKey) (`_admin_call` has its own, for the admin channel)
        finally:
            if name not in engine_read_cache.PURE_READS:
                # ...and again once it has landed OR FAILED: a write that timed out client-side may still have been applied by the engine
                engine_read_cache.invalidate(user)
                if not _is_structured_nap_refusal(name, res):  # review of #2737: a refused nap is a no-op, not a mutation (a failed/timed-out call still counts: res is None)
                    _MUTATION_COUNT[user or ""] = _MUTATION_COUNT.get(user or "", 0) + 1  # ORW-167: lets the agent loop tell "this turn changed the game" at turn end
        if name in ("sealedFromHouse", "knowledgeScopeManifest"):
            _rings.record_io(name, args, True, int((_t.monotonic() - t0) * 1000),
                             {"_stripped": "io-ring-sealed"}, user=user)
        else:
            _rings.record_io(name, args, True, int((_t.monotonic() - t0) * 1000), res, user=user)
        return res
    except Exception as e:
        if name in ("sealedFromHouse", "knowledgeScopeManifest"):
            _rings.record_io(name, args, False, int((_t.monotonic() - t0) * 1000),
                             {"_stripped": "io-ring-sealed"}, user=user)
        else:
            _rings.record_io(name, args, False, int((_t.monotonic() - t0) * 1000),
                             f"{type(e).__name__}: {e}", user=user)
        raise
    finally:
        _ENGINE_INFLIGHT["n"] -= 1
        _note_engine_time(name, _started_with, int((_t.monotonic() - t0) * 1000), _ok)


async def _call_inner(name: str, args: dict | None = None, user: str | None = None, timeout: float | None = None, *, quiet: bool = False) -> dict:
    """Invoke a player-channel tool over the engine's HTTP MCP transport, for `user`'s sandbox.
    `timeout` overrides the default for latency-sensitive FRAMING calls (C18: a hung engine must
    fail a turn's framing in ~2s, not stall it for the full default)."""
    if quiet:
        return await _post_tool("/player/call", name, args, user, timeout=timeout, quiet=True)
    return await _post_tool("/player/call", name, args, user, timeout=timeout)


async def update_casting(fields: dict | None = None, user: str | None = None) -> dict:
    """Record casting-interview answers as they land (0050) — any subset of fields, any number
    of times pre-game (interviewNotes accumulate). Returns the engine's casting status:
    { known, missing, next, ready } — the ENGINE picks the interview's next step. A call after
    the season starts records nothing and reports done."""
    allowed = {"playerName", "archetype", "strategyStyle", "personaArchetype",
               "personaStrategyStyle", "backstory", "motivation", "privateStrategy",
               "interviewNotes",
               # #1326: the player's optional pronoun/presentation answer — the engine's intake
               # normalizes synonyms (pronouns/gender/…) and validates the value; dropping it
               # here silently severed the schema-advertised field from the engine (PR #1346).
               "genderPresentation",
               # ORW-1176: the player's age and look, asked during casting ("unstated" = declined).
               "playerAge", "playerAppearance",
               # The cast photo is the FIRST casting step (optional/skippable): the FE records
               # how it was handled — "uploaded" (photo finalized) or "skipped". A plain string
               # scalar, so the generic `elif str(value).strip()` branch below carries it through.
               "castPhoto"}
    args: dict = {}
    for key, value in (fields or {}).items():
        if key not in allowed or value is None:
            continue
        if key == "interviewNotes":
            notes = [value] if isinstance(value, str) else list(value)
            notes = [str(n) for n in notes if str(n).strip()]
            if notes:
                args[key] = notes
        elif str(value).strip():
            args[key] = str(value)
    return await _call("updateCasting", args, user=user)


# --- G8: createCharacter-in-flight marker -------------------------------------------------------
# createCharacter is the engine's heaviest call (sandbox mint + 16-cast generation + soul seeding
# through the synchronous embedding bridge, ADR 0004). While it runs, a /health probe can stall or
# time out — which is NOT an outage, just casting being finalized. This module-level marker lets
# /api/orwell/health say so (`busy: "creating"`), and the engine-status banner shows an in-fiction
# holding line instead of the false red "engine unavailable". Process-local on purpose (like
# _LAST_ERROR): it describes THIS front-end's in-flight work.
_CREATING_IN_FLIGHT = 0


def creating_in_flight() -> bool:
    """True while a createCharacter call from this front-end is in flight (G8)."""
    return _CREATING_IN_FLIGHT > 0


async def create_character(player_name: str | None = None, *, archetype=None, strategy_style=None,
                           seed=None, confirm_restart: bool = False, keep_character: bool = False,
                           start: str | None = None, return_as: int | None = None,
                           user: str | None = None,
                           persona_archetype=None, persona_strategy_style=None,
                           backstory=None, motivation=None, private_strategy=None,
                           interview_notes=None, gender_presentation=None) -> dict:
    """Finalize the casting interview (0050) and start a new game in this user's sandbox.
    Returns the Vault-free game state (with the player's casting card).

    The engine finalizes FROM everything `update_casting` recorded; arguments here fill gaps
    or override field-by-field — so `player_name` is optional when the interview already
    recorded one (the engine rejects creation when no name exists anywhere). Over a STARTED
    game the engine no-ops unless `confirm_restart` is set (B36 guard); the /new-game route
    additionally 409s so the UI gets an honest signal instead of a silent no-op.
    """
    args: dict = {}
    if player_name and str(player_name).strip():
        args["playerName"] = str(player_name).strip()
    if archetype:
        args["archetype"] = archetype
    if strategy_style:
        args["strategyStyle"] = strategy_style
    if persona_archetype:
        args["personaArchetype"] = persona_archetype
    if persona_strategy_style:
        args["personaStrategyStyle"] = persona_strategy_style
    if backstory:
        args["backstory"] = backstory
    if motivation:
        args["motivation"] = motivation
    if private_strategy:
        args["privateStrategy"] = private_strategy
    if gender_presentation and str(gender_presentation).strip():
        # #1326: optional by design — forwarded only when the player actually answered; the
        # engine validates/normalizes the value (never force-filled).
        args["genderPresentation"] = str(gender_presentation).strip()
    if interview_notes:
        if isinstance(interview_notes, str):  # a lone note arrives as a bare string sometimes
            interview_notes = [interview_notes]
        args["interviewNotes"] = [str(n) for n in interview_notes if str(n).strip()]
    if seed is not None:
        args["seed"] = seed
        args["isolateSeason"] = True  # ORW-921: an explicit seed is a test or a replay; a restart carries nothing of the dead season, so the seed deals the same season on any stack
    args.update(_avoid_args(user, seed))
    if confirm_restart:
        args["confirmRestart"] = True
    if keep_character:
        # 0056: on a confirmed restart, carry the prior player's CHARACTER into the new season
        # (the engine re-supplies their authored fields; the same houseguest returns to a new cast).
        args["keepCharacter"] = True
    if start in ("new", "return"):
        args["start"] = start  # ORW-739 / 0208: the player's own choice; the engine validates it
    if return_as is not None:
        args["returnAs"] = int(return_as)  # ORW-739: the season number of one of the player's own previous characters
    global _CREATING_IN_FLIGHT
    _CREATING_IN_FLIGHT += 1  # G8: /health reports busy="creating" while this runs
    try:
        res = await _call("createCharacter", args, user=user)
    finally:
        _CREATING_IN_FLIGHT -= 1
    # Only a season the engine actually CREATED is a reset — a refusal (`createRefused`: in-progress,
    # casting-incomplete, …) leaves the live season untouched, so its per-season caches must survive.
    # Same success test as agent_loop's finalize check (started AND not refused).
    if isinstance(res, dict) and res.get("started") and not res.get("createRefused"):
        if seed is None:  # an explicit seed is a test or a replay: not remembered
            _record_recent_season(user, res)
        _notify_season_reset(user)
    return res


# ── the pending-decision kinds the FE relays to submitDecision (ONE source of truth) ──────────────
# Mirrors the engine's `PendingDecisionView["kind"]` union (src/ports/GameSession.ts) EXACTLY. Every FE
# seam that validates a decision kind (the REST relay, the WS relay, the model's submitDecision tool +
# its schema enum) reads THIS set — three hand-copied lists drifted apart before (deal-offer and
# secret-veto were rejected everywhere ⇒ the game froze on an answer it could not accept).
# `tests/test_decision_kinds_master.py` pins it to the engine union so it can never drift again.
DECISION_KINDS: frozenset = frozenset({
    "nominations", "veto-decision", "comp-intent", "comp-round", "houseguests-choice",
    "replacement", "eviction-vote", "tie-break", "final-eviction",
    "goodbye-message", "finale-statement", "finale-answer",
    "juror-question", "juror-vote",
    # 0130 — the player-evictee's own exit interview (posture + optional words).
    "exit-interview",
    # 0133 — an early-evicted player's spectator choice (watch | skip) and finale-night interview.
    "spectator-choice", "finale-interview",
    # 0061 — the sanctioned confirmed self-eviction.
    "self-evict",
    # 0025 — the reactive-twist secret veto (the holder's private use/pass).
    "secret-veto",
    # 0123 — the player's in-chat answer to a houseguest's deal offer (vote: accept | decline).
    "deal-offer",
    # ORW-596 — the player's own answer (vote: deny | admit | redirect, statement: their words) to an NPC's public accusation at a house meeting. Open state like a deal offer, never a card.
    "meeting-answer",
    # ORW-743 - the player tells the room the thing it is talking about, first (statement: their own words, verbatim). Open state, never a card.
    "say-it-first",
    # ORW-281 4a — a WATCH step of a staged ceremony. NOT a decision: it is answered by advanceGame (Continue); the engine REFUSES submitDecision for it
    # (typed). It lives in the union only because the engine's pending-kind union carries it; card-only, never model-submittable.
    "ceremony-step",
})

# PO RULING 2026-11-03 (Ryne): big irreversible choices must be confirmed on the decision CARD — prose never
# binds them, even a clearly-worded line. The model's `submitDecision` tool may therefore submit ONLY these
# low-stakes / in-chat kinds (an allow-list, so a NEW decision kind is card-only by default — fail closed):
#   comp-intent / comp-round — the player's competition approach (the engine owns the outcome);
#   deal-offer               — the in-chat accept/decline of an NPC's open offer (a light social choice);
#   meeting-answer           — the player's own in-chat answer to an accusation at a house meeting (their words; open state, never a card);
#   say-it-first             — ORW-743: the player tells the room, in their own words, what it has been talking about about them (open state, never a card).
# Every other kind (nominations, veto-decision, secret-veto, eviction-vote, tie-break, final-eviction,
# goodbye-message, finale-*, juror-*, exit-interview, replacement, houseguests-choice, self-evict) is bound
# ONLY by the player's own confirm on its card (POST /api/orwell/decision or the WS relay — unchanged).
# `tests/test_a6_model_submit_gate.py` pins this set and its parity with the card's HIGH_STAKES_KINDS.
MODEL_SUBMITTABLE_KINDS: frozenset = frozenset({"comp-intent", "comp-round", "deal-offer", "meeting-answer", "say-it-first"})
CARD_ONLY_KINDS: frozenset = DECISION_KINDS - MODEL_SUBMITTABLE_KINDS


# ── season-reset listeners ──────────────────────────────────────────────────────────────────────
# Every season start (first game, confirmed restart, next season) goes through createCharacter, and
# a God-Mode sandbox reset wipes the season too. FE modules that keep PER-SEASON state keyed only by
# user (e.g. the knowledge wall's last-good sealed manifest) register a clearer here, so a previous
# season's state can never bleed into the next one. Listeners are fail-soft and never raise.
_SEASON_RESET_LISTENERS: list = []


def on_season_reset(fn) -> None:
    """Register ``fn(user)`` to run after a season is created or reset for ``user``."""
    if fn not in _SEASON_RESET_LISTENERS:
        _SEASON_RESET_LISTENERS.append(fn)


def _record_recent_season(user: str | None, res: dict) -> None:
    """ORW-508: remember the cast that just shipped (names, towns, jobs, marks) so the next cast avoids it. A season
    started with an explicit seed is a test or a replay and is not remembered. Fail-soft."""
    try:
        from src import orwell_recent_seasons
        orwell_recent_seasons.record_season(user, orwell_recent_seasons.facts_of_house(res.get("house")))
    except Exception as e:
        # Fail-soft (a season start must never break on it), never silent: the next cast then avoids nothing new.
        try:
            from src import log_rings

            log_rings.record_soft_failure("recent-seasons:record-failed", e, corrected="next cast not steered off this one", user=user)
        except Exception:  # failsoft-ok: recorder-self (the recorder itself failed; the warning below still logs it)
            logger.warning("[orwell] recent-seasons record failed for user=%s", user, exc_info=True)


def _notify_season_reset(user: str | None) -> None:
    for fn in list(_SEASON_RESET_LISTENERS):
        try:
            fn(user)
        except Exception:
            # Fail-soft (a listener must never break createCharacter), but never silent.
            logger.warning("[orwell] season-reset listener %r failed for user=%s", fn, user, exc_info=True)


def _avoid_args(user: str | None, seed) -> dict:
    """ORW-508: the recent-seasons ``avoid`` lists for a NEW cast, as an engine argument. Nothing for an explicit
    seed (tests and replays stay deterministic) or when nothing is remembered. Fail-soft."""
    if seed is not None:
        return {}
    try:
        from src import orwell_recent_seasons
        avoid = orwell_recent_seasons.avoid_for(user)
    except Exception:
        return {}
    return {"avoid": avoid} if avoid else {}


async def pre_seed_cast(seed: int | None = None, user: str | None = None) -> dict:
    """Feature 0065: pre-warm the player-INDEPENDENT cast off the season seed BEFORE the casting
    interview ends, so the FE can deeply author it (``record_cast_profile``) and the portrait prompts
    read the FINISHED store. Returns ``{ warmed, seed, house, portraitPrompts, alreadyWarmed?, refused? }``
    — the Vault-free roster + cast portrait prompts. Mints + persists the season seed (which
    ``createCharacter`` then adopts). Idempotent; a no-op refusal once a season is running."""
    args: dict = {}
    if seed is not None:
        args["seed"] = seed
    args.update(_avoid_args(user, seed))
    return await _call("preSeedCast", args, user=user)


async def pre_seed_next_season(seed: int | None = None, profile: dict | None = None,
                               user: str | None = None) -> dict:
    """Feature 0065 (advance-warm): pre-warm the NEXT season's cast DURING the current season's finale,
    off a NEW seed, into a per-user HOLDING STORE that survives the cutover rotation. Unlike
    ``pre_seed_cast`` (which is REFUSED while a season runs), this generates the next cast WITHOUT
    touching the active season; the confirmed next-season cutover ADOPTS it. Optionally deep-authors ONE
    held houseguest (``profile`` = the same shape ``record_cast_profile`` takes) — the write-back lands on
    the HOLDING store, never the live cast. Returns ``{ warmed, seed, house, portraitPrompts, authored?,
    alreadyWarmed?, refused? }`` — the Vault-free roster + cast portrait prompts. Idempotent; durable."""
    args: dict = {}
    if seed is not None:
        args["seed"] = seed
    if profile is not None:
        args["profile"] = profile
    args.update(_avoid_args(user, seed))
    return await _call("preSeedNextSeason", args, user=user)


async def record_cast_profile(profile: dict, user: str | None = None) -> dict:
    """Feature 0058 / L28b: write an LLM-AUTHORED houseguest profile BACK to the engine, which
    becomes the airtight source of truth. ``profile`` carries ``houseguestId`` plus any of the
    PUBLIC fields (``biography``, ``vocation``, ``physicalCharacteristics``, ``voice`` — the 0084
    idiolect fingerprint, folded whole-or-nothing) and HIDDEN fields
    (``secrets``, ``trueGoals``, ``weakness``, ``dayOnePerception``). The engine validates
    (non-player-mirroring), keeps ``vocation`` in lockstep with the biography and re-grounds the
    hidden stakes off it (#849), splits across the Vault Wall, re-derives threads, and re-seals —
    returning field NAMES only (never a hidden value). Vault-free response by construction."""
    return await _call("recordCastProfile", profile, user=user)


async def record_cast_identity(facets: dict, user: str | None = None) -> dict:
    """Issue #544 (the AI half of the 0063 diversity floor): write the LLM-PROPOSED whole-cast
    DESCRIPTIVE identity facets BACK to the engine. ``facets`` is ``{ <houseguestId>: { ethnicity?,
    genderPresentation?, orientation?, out?, age? } }`` — descriptive identity ONLY, never a hidden
    game weight. The engine validates + REPAIRS the proposal against the U.S.-population proportional
    targets (so a lazy/biased/monochrome proposal can never skew the cast), re-grounds skin tone from
    the final heritage, folds the PUBLIC facets onto the byte-stable cast, and re-seals each PRIVATE
    orientation into the Vault. Returns ``{ accepted, applied, reason? }`` — counts only, Vault-free.
    Lands on the pre-warmed cast pre-game (or the live house). Idempotent; with no proposal the
    deterministic floor stands."""
    return await _call("recordCastIdentity", {"facets": facets}, user=user)


async def record_cast_genesis(proposal: dict, user: str | None = None) -> dict:
    """Feature 0116 (phase 2): write the LLM-PROPOSED whole-cast SKELETON BACK to the engine, which
    validates it against the envelope it owns and commits it onto the pre-warmed cast. ``proposal`` is
    ``{ "npcs": [ { id?, name?, identity?, archetype?, vocation?, hometown?, demeanor?, background?,
    biography?, presentation?, appearance?, age?, stats?, hiddenElements? } ], "ties"?: [ { a, b, nature?,
    backstory? } ] }`` — descriptive identity + BANDED stats + the pre-show tie graph, NEVER a hidden game
    weight. The ENGINE clamps every stat total into its band (no model number escapes), enforces the
    cast-wide variance floor, validates names (uniqueness / plausibility / the legacy deny-list /
    player-collision), closes the hidden-element kinds + C9-gates them, sanity-checks the tie graph, strips
    any hidden weight, folds the committed skeleton onto the byte-stable warmed cast, and seals the hidden
    half into the Vault. Returns ``{ accepted, committed, violations, varianceOk, reason? }`` — structured
    Vault-free violations only, never a hidden value. A PRE-GAME operation (``preSeedCast`` must have run;
    refused once a season is running). Idempotent; with no proposal the deterministic floor stands."""
    return await _call("recordCastGenesis", proposal, user=user)


async def record_world_snapshot(snapshot: dict, user: str | None = None) -> dict:
    """Feature 0062: write a REAL captured move-in zeitgeist BACK to the engine, which persists it
    as the single FROZEN artifact and RECALLS it (never re-searches) all season. ``snapshot`` carries
    an optional ``capturedFor`` / ``capturedAt`` plus any subset of the PUBLIC ``slices``
    (``screen``, ``music``, ``sports``, ``news``, ``internet``, ``mood``) — the shared real-world
    flavor the whole cast moved in WITH. The FE owns the concrete web-search capture (like the 0051
    image port); empty slices keep the fallback's value (non-degradation). Returns
    ``{ accepted, source }``. Public flavor only — no Vault, no game input."""
    return await _call("recordWorldSnapshot", snapshot, user=user)


async def record_npc_traits(req: dict, user: str | None = None) -> dict:
    """ORW-319 (spec 0146 lane 1): write each houseguest's model-read habits + season-aim hint BACK to the engine, which validates them
    against closed sets and keeps each houseguest's first record (write-once). ``req`` is ``{"traits": [{id, habits, aimHint?, aimWhy?}]}``.
    Returns ``{accepted, rejected}``. Engine-side only (an aim is a motive)."""
    return await _call("recordNpcTraits", req, user=user)


async def record_npc_reflections(req: dict, user: str | None = None) -> dict:
    """ORW-320 (spec 0146 slice 7): write the post-crown nightly reflections BACK to the engine (``{"reflections": [{id, night, reflection}]}``). The engine
    refuses until the season is finished, validates, and keeps the first record per houseguest-night. Returns ``{accepted, rejected, reason?}``."""
    return await _call("recordNpcReflections", req, user=user)


async def record_episode_titles(titles: list, user: str | None = None) -> dict:
    """ORW-807 (0200 your edit): write the narrator's authored episode titles BACK to the engine (``[{week, title}]``). The engine refuses until the
    season is finished, cleans and caps each title, and keeps the first title per week. Returns ``{accepted, recorded, reason?}``."""
    return await _call("recordEpisodeTitles", {"titles": list(titles)}, user=user)


async def record_house_culture(req: dict, user: str | None = None) -> dict:
    """ORW-319 (spec 0146 lane 2): write the season's house culture (spots, rituals, a running joke) BACK to the engine (validated,
    write-once). Returns ``{accepted, reason?}``."""
    return await _call("recordHouseCulture", req, user=user)


async def record_group_identity(req: dict, user: str | None = None) -> dict:
    """ORW-566 part c (spec 0183): write the model's words for one group (``{groupId, name?, ritual?, signal?, insideJoke?}``) BACK to the engine
    (validated, write-once per group id). Returns ``{accepted, reason?}``."""
    return await _call("recordGroupIdentity", req, user=user)


async def groups_awaiting_words(user: str | None = None) -> list:
    """ORW-566 part c: the groups (new alliances, close pairs with a habit) still waiting for their words: ids, member ids, a room, the house culture
    and the names other groups carry. ``[]`` pre-game / flag off. FE-driven; never rendered, never shown to the model that plays the game."""
    out = await _call("groupsAwaitingWords", {}, user=user)
    return out if isinstance(out, list) else []


async def alliance_name_tickets(user: str | None = None) -> list:
    """ORW-566 part c2 (spec 0183): tonight's fixed-size batch of sealed naming prompts, ``[{ticket, prompt}]``. Anonymous by construction (traits shared by
    many living houseguests and the house culture; no id, name, count, room or day). ``[]`` pre-game / flag off / nothing outstanding. FE-driven; never rendered."""
    out = await _call("allianceNameTickets", {}, user=user)
    return out if isinstance(out, list) else []


async def record_alliance_name(req: dict, user: str | None = None) -> dict:
    """ORW-566 part c2: answer one sealed-prompt ticket (``{ticket, name}``). The engine answers a bare ``{accepted}`` receipt, the same for a real and a decoy ticket."""
    return await _call("recordAllianceName", req, user=user)


async def world_snapshot_view(user: str | None = None) -> dict | None:
    """Feature 0062 (BE-103 close-out, the G5 gap): read the Vault-free projection of the FROZEN
    move-in zeitgeist ``record_world_snapshot`` captured — ``{ capturedFor, source, slices,
    offscreenPrompt }``. ``offscreenPrompt`` is the engine's already-rendered, already-Vault-free
    off-screen-channel block, consumed by ``orwell_offscreen_texture`` so NPC-to-NPC scenes are
    colored by the SAME shared world the player's own moments are (spec §5). Returns ``None`` pre-game
    or when no snapshot was ever captured (the §8 fail-soft skip) — public flavor only, never a game
    input (§6)."""
    result = await _call("worldSnapshotView", {}, user=user)
    return result if isinstance(result, dict) else None


async def day_ledger(user: str | None = None) -> list:
    """ORW-271: the Vault-free append-only per-night day ledger (``[{day, tier, events, themes, text?, coversDays?, merged?}]``).
    Fail-soft: any engine error or non-list answer reads as ``[]`` (the prompt then simply sends the raw history, as before)."""
    try:
        result = await _call("dayLedger", {}, user=user)
    except Exception as e:
        from src import log_rings
        log_rings.record_soft_failure("day-condense:ledger-read-failed", e, corrected="raw history", user=user)
        return []
    return result if isinstance(result, list) else []


async def record_day_summary(day: int, text: str, tier: str = "day", covers_days: list | None = None,
                             user: str | None = None) -> dict:
    """ORW-271: FE-driven write-back of the model-authored summary of a closed in-game day (or, ``tier="week"``, of the
    ``covers_days`` range). Idempotent per (day, tier) in the engine. Fail-soft: never raises; returns ``{accepted: False, ...}``."""
    args: dict = {"day": day, "text": text}
    if tier == "week":
        args["tier"] = "week"
        if covers_days:
            args["coversDays"] = list(covers_days)
    try:
        result = await _call("recordDaySummary", args, user=user)
    except Exception as e:
        from src import log_rings
        log_rings.record_soft_failure("day-condense:write-back-failed", e, corrected="raw history", user=user)
        return {"accepted": False, "reason": f"error: {e}"}
    return result if isinstance(result, dict) else {"accepted": False}


async def record_producer_profile(overlay: dict, user: str | None = None) -> dict:
    """Issue #1626 (increment 3): write an LLM-AUTHORED, richer OFF-CAMERA PRODUCER persona BACK to the
    engine, which folds it onto the seeded producer as the source of truth. ``overlay`` carries any
    subset of the OPEN-SET public-voice fields — ``archetype`` (core temperament / register),
    ``demeanor``, ``disposition``, ``wit``, ``quirk``, ``backstory`` — all optional prose strings. The
    engine validates (open-set voice PROSE only; strips any stat/soul/number vocabulary), ACCUMULATES
    onto the seeded floor (a field the model omits keeps its seeded value; a later authoring never
    loses a facet), and NEVER changes the seeded NAME — the byline stays byte-stable, so a ``name`` in
    the payload is ignored. Returns ``{ accepted, fields, reason? }`` — the accepted field NAMES only,
    Vault-free by construction. Mirror of the 0058 ``record_cast_profile`` handshake, scaled to the
    single producer."""
    return await _call("recordProducerProfile", overlay, user=user)


async def get_offscreen_scene_skeletons(user: str | None = None) -> list:
    """Feature 0070 / ORW-1526: the sound-line batches the engine still wants: ``{tone, brief, wanted}``.
    A fixed set of tones; it says nothing about any off-screen scene. Returns ``[]`` on any non-list reply."""
    result = await _call("getOffscreenSceneSkeletons", {}, user=user)
    return result if isinstance(result, list) else []


async def record_offscreen_scene_texture(tone: str, lines: list, user: str | None = None) -> dict:
    """Feature 0070 / ORW-1526: write one tone's sound lines BACK; the engine screens and keeps them.
    Returns ``{ ok: bool }``."""
    return await _call("recordOffscreenSceneTexture", {"tone": tone, "lines": lines}, user=user)


async def competition_staging_view(user: str | None = None) -> dict | None:
    """Feature #1400 READ: the Vault-free 'what to hand the model' projection for the currently-staging
    competition — ``{comp, type, week, format, participants, winner, dropOrder, library}``. The engine
    hands the ALREADY-FIXED winner + drop order (the model dresses a decided result, it can never touch
    it), so the FE can author a theme + per-round fiction MATCHED to it. ``None`` unless generative
    competitions are enabled on the engine AND a comp has resolved its roll. Vault-free (names + the
    public drop ORDER, never a score/number)."""
    result = await _call("competitionStagingView", {}, user=user)
    return result if isinstance(result, dict) else None


async def record_competition_fiction(fiction: dict, user: str | None = None) -> dict:
    """Feature #1400 WRITE-BACK: write the model-authored competition fiction BACK to the engine. The
    engine VALIDATES (hard) that every elimination in ``fiction['eliminations']`` maps to the fixed drop
    order EXACTLY; on any mismatch it is REJECTED and the deterministic 0042 library floor stands (the
    model can never rename who goes or in what order). ``fiction`` carries ``{comp, week, theme, premise,
    winReads?, eliminations: [{id, fiction}]}``. Presentation-only — never perturbs a seeded roll.
    Returns ``{ accepted: bool, reason?: str }``."""
    return await _call("recordCompetitionFiction", fiction, user=user)


async def get_game_state(user: str | None = None, timeout: float | None = None) -> dict:
    """Current Vault-free game state for this user: phase, the player's card, the house roster.

    The engine refuses a no-game user with a 404 "no active game" (it won't mint a sandbox just to
    answer a probe). That is NOT an outage — it is the ordinary pre-game state, so map it to
    ``{"started": False}``. A genuine engine outage still raises, so callers fail closed only then."""
    try:
        return await _call("getGameState", {}, user=user, timeout=timeout if timeout is not None else _FRAMING_TIMEOUT)
    except EngineToolError as e:
        if e.no_game:
            return {"started": False}
        raise


async def pipeline_cast(user: str | None = None, timeout: float | None = None) -> dict:
    """ORW-969: the FULL cast (every houseguest, arrived or not) for SERVER-SIDE casting jobs only: the house-entry gate, the habits step, the authoring backfills.

    ``get_game_state`` withholds the houseguests who have not walked in yet during the premiere (ORW-710), which is right for the browser and the narrator and blind for a job that
    must check every card. This read is the engine's unadvertised ``pipelineCast``: ``{started, total, unarrivedCount, house: [...]}`` with the same public house entries. It must
    never be returned by a route or handed to the narrator. A no-game user reads as ``{"started": False}`` (as ``get_game_state``); an engine without the tool raises, and
    ``orwell_cast_authoring.pipeline_cast_for`` turns that into "unavailable" so the callers fall back to the met-only read."""
    try:
        return await _call("pipelineCast", {}, user=user, timeout=timeout if timeout is not None else _FRAMING_TIMEOUT)
    except EngineToolError as e:
        if e.no_game:
            return {"started": False}
        raise


# ORW-997: per user, whether the latest staged-premiere release (an arrival or a toast batch) was already voiced by an earlier reply. Set by the FE's per-turn premiere hook; read by `get_moment_prompt` so
# the moment prompt marks the entrance `voiced` (the narrator never plays the same release twice, and is not handed upcoming speakers).
_ENTRANCE_VOICED: dict = {}


def set_entrance_voiced(user, voiced: bool) -> None:
    """ORW-997: record whether the latest staged-premiere release was already voiced (False clears it)."""
    k = str(user or "")
    if voiced:
        _ENTRANCE_VOICED[k] = True
    else:
        _ENTRANCE_VOICED.pop(k, None)


# ORW-1336 / ORW-1335: the player's own line this turn (and the story's previous reply), per user, so the moment prompt can say who the
# line is aimed at and who it asks about. Set once per player message before the framing; cleared on a turn with no player line.
_DEAL_PITCH: dict = {}


def set_deal_pitch(user, value: bool | None) -> None:
    """ORW-1291 (TC-3.3, behind ORWELL_READING_CALL): whether the reading found a deal pitch this turn. Only an explicit False is ever sent (`dealPitch`); None/True send nothing, so the request is today's. Never raises."""
    k = str(user or "")
    if value is False:
        _DEAL_PITCH[k] = False
    else:
        _DEAL_PITCH.pop(k, None)


_PLAYER_LINE: dict = {}
_PLAYER_LINE_MAX = 4000
_PREV_REPLY_MAX = 4000


def set_player_line(user, text: str | None, previous_reply: str | None = None) -> None:
    """ORW-1336: remember this turn's player line for ``getMomentPrompt`` (None or blank clears it). Never raises."""
    k = str(user or "")
    if not isinstance(text, str) or not text.strip():
        _PLAYER_LINE.pop(k, None)
        return
    entry = {"playerLine": text[:_PLAYER_LINE_MAX]}
    if isinstance(previous_reply, str) and previous_reply.strip():
        entry["previousReply"] = previous_reply[-_PREV_REPLY_MAX:]
    _PLAYER_LINE[k] = entry


async def get_moment_prompt(moment: str | None = None, user: str | None = None, timeout: float | None = None,
                            brief: dict | None = None, world_first: bool = False, snapshot_id: str | None = None,
                            prose_toolless: bool = False) -> dict:
    """The managed system prompt to inject for this user's current (or given) moment.

    ``brief`` (Showrunner memory, ORWELL_SHOW_BRIEF): when given, the engine also returns ``showBrief`` — the
    terminal Show Brief for this turn. Omitted (the default) ⇒ the call and its response are byte-identical.
    ORW-1247 (world first): ``world_first=True`` (only ever passed under ``settings.world_first_enabled()``) sends ``worldFirst`` (the narrator prompt stops inviting ``feltMinutes``) and ``snapshot_id`` sends the
    ``snapshotId`` ``settleWorld`` returned for this turn; False / None send nothing, so the request is exactly main's."""
    args: dict = {}
    if moment:
        args["moment"] = moment
    if world_first is True:
        args["worldFirst"] = True
        if isinstance(snapshot_id, str) and snapshot_id:
            args["snapshotId"] = snapshot_id
    if prose_toolless is True:
        args["proseToolless"] = True  # ORW-1328: the standing instructions drop the calling guidance for tools the request does not hold
    if brief is not None:
        args["brief"] = brief
    if _ENTRANCE_VOICED.get(str(user or "")):
        args["entranceVoiced"] = True  # ORW-997
    if _DEAL_PITCH.get(str(user or "")) is False:
        args["dealPitch"] = False  # ORW-1291
    _pl = _PLAYER_LINE.get(str(user or ""))
    if _pl:
        args.update(_pl)  # ORW-1336 / ORW-1335: who the player's line is aimed at, read by the engine
    try:
        from src.zero_clocks import zero_clocks_on
        if zero_clocks_on():
            args["zeroClocks"] = True  # ORW-377: the narrator is handed the part of the day, never the clock time (presentation only)
    except Exception:
        pass
    return await _call("getMomentPrompt", args, user=user, timeout=timeout if timeout is not None else _FRAMING_TIMEOUT)


async def recall_scene_memories(with_ids: list | None = None, cue: str | None = None,
                                user: str | None = None, timeout: float | None = None) -> dict:
    """Feature #1394 — the Vault-free WITNESSED past moments involving the houseguest(s) the player is
    in a scene with ({with_ids}), ranked against the scene cue ({cue}), for the narrator to reference
    ('you told me on day 3 you'd never write my name down'). The engine reads ONLY the player's visible
    projection — witnessed/journal-visible events, NEVER the Vault. Returns { moments: [...] } — [] when
    there is no relevant history (recall absence is not a failure). Framing-timeout by default, like
    get_moment_prompt (it rides the same per-turn framing budget)."""
    args: dict = {}
    if with_ids:
        args["withIds"] = list(with_ids)
    if cue:
        args["cue"] = cue
    return await _call("recallSceneMemories", args, user=user,
                       timeout=timeout if timeout is not None else _FRAMING_TIMEOUT)


async def run_competition(comp_type: str | None = None, participant_ids: list | None = None, user: str | None = None) -> dict:
    """Ask the engine to resolve a competition over this user's LIVE house. Engine-owned
    stats decide it; we receive only the winner (name) — no stats/scores."""
    args: dict = {}
    if comp_type:
        args["type"] = comp_type
    if participant_ids:
        args["participantIds"] = participant_ids
    return await _call("runCompetition", args, user=user)


_WITNESS_ID_RE = re.compile(r"(?:player|npc:\d+)")


def witness_set_for(initiator, with_ids) -> tuple:
    """ORW-1022: the engine refuses a whole recordInteraction when witnessSet is not an array of houseguest ids
    ('player' or 'npc:<n>'). A bare string or single id is coerced to a one-entry list (iterating it char by char
    produced the refused shape), entries that are not ids are dropped. Returns (witness_list, dropped_count)."""
    if isinstance(with_ids, (str, int)) and not isinstance(with_ids, bool):
        with_ids = [with_ids]
    elif not isinstance(with_ids, (list, tuple, set)):
        with_ids = []
    init = initiator if isinstance(initiator, str) and _WITNESS_ID_RE.fullmatch(initiator) else "player"
    dropped = 0
    witness = [init]
    for w in with_ids:
        if isinstance(w, str) and _WITNESS_ID_RE.fullmatch(w.strip()):
            if w.strip() not in witness:
                witness.append(w.strip())
        else:
            dropped += 1
    if "player" not in witness:
        witness.append("player")
    return witness, dropped


async def record_interaction(content: str, with_ids: list | None = None, initiator: str = "player", kind: str | None = None, consequence: dict | None = None, expected_beat_seq: int | None = None, idempotency_key: str | None = None, felt_minutes: int | None = None, assurance: dict | None = None, heard_about_me: dict | None = None, promise: dict | None = None, statement: dict | None = None, pact: dict | None = None, fold_onto: str | None = None, own_secret: bool = False, user: str | None = None) -> dict:
    """Record a player-present scene as an engine event (player-witnessed → the player's
    knowledge, never the Vault). An optional `kind` folds the hidden relationship impact (0023);
    an optional Vault-free `consequence` descriptor (ADR 0005) lets the caller PROPOSE which
    houseguests' feelings move, in which direction, with what relative emphasis — the engine still
    owns the magnitude. With neither supplied the request is byte-identical to the kind-only path.

    0065 Part A — an optional `expected_beat_seq` compare-and-swap token is threaded in ONLY when
    provided; if it no longer matches the engine's committed beatSeq the call is refused (409
    `stale-beat`). Absent ⇒ the request is identical to today (the FE owns the per-turn capture/
    attach of the token — sequenced after this engine slice).

    A10 / #591 / R1c — an optional `idempotency_key` (0065 Part B, extended to this port) is threaded
    in ONLY when provided. A fold-bearing scene the FE re-drives after a stale-409 (the #591 retry + the
    CON-11 deferred-fold queue) reuses the SAME key across every attempt, so the engine applies the fold
    AT-MOST-ONCE: under sustained two-window concurrency two turns can drain the same deferred fold and
    re-drive it, and the key is what stops that from double-folding the hidden layer (CAS alone can't —
    both re-drives carry a valid reconciled token). Absent ⇒ byte-identical to the pre-key path."""
    witness, _dropped_w = witness_set_for(initiator, with_ids)
    if _dropped_w:
        try:  # ORW-1022: a counted, visible degrade: ids the engine would have refused the whole write over
            from src import log_rings
            log_rings.record_soft_failure(
                "engine-write:witness-ids-dropped",
                f"recordInteraction: dropped {_dropped_w} witness entr(ies) that are not houseguest ids",
                corrected="invalid-ids-dropped")
        except Exception:  # failsoft-ok: the health record must never break the write
            pass
    req: dict = {"initiator": initiator, "witnessSet": witness, "content": content}
    if kind:
        req["kind"] = kind
    if consequence:
        req["consequence"] = consequence
    if expected_beat_seq is not None:
        req["expectedBeatSeq"] = expected_beat_seq
    if idempotency_key is not None:
        req["idempotencyKey"] = idempotency_key
    if isinstance(fold_onto, str) and fold_onto:  # ORW-1314: the fold lands on the scene event already recorded at display (no second event)
        req["foldOnto"] = fold_onto
    # Phase 2 (duration-based clock): the LLM's proposal for how long this scene FELT, in in-game minutes.
    # The engine clamps it and advances the day clock by that bounded duration (pacing-only; clock-gated).
    # Guard finite + bounded (mirrors the auto-record belt): a NON-FINITE proposal (`float('inf')`/nan,
    # which `json.loads` yields from `1e309`) or an absurd magnitude must fall back to "no duration" —
    # forwarding `inf` would crash the engine JSON encode / clamp, silently dropping the scene fold.
    if isinstance(felt_minutes, (int, float)) and not isinstance(felt_minutes, bool) and 0 < felt_minutes < 1_000_000:
        req["feltMinutes"] = felt_minutes
    # B4 slice 6: a casual assurance the scene carried ({kind: safe|vote|loyal, from?: npc id}). Threaded ONLY when well-formed; the engine ignores it unless ORWELL_ASSURANCES is on
    # (so absent / flag off => byte-identical). Never a number: the engine owns the sincerity.
    if isinstance(assurance, dict) and assurance.get("kind") in ("safe", "vote", "loyal"):
        req["assurance"] = {k: v for k, v in assurance.items() if k in ("kind", "from")}
    # B24 (ORWELL_HEARD_ABOUT_ME): an NPC in the scene TOLD the others something about the player ({nature: targeting|betrayal, from: the teller npc id}). Closed nature only, forwarded ONLY when
    # well-formed; the engine owns how far each listener believes it and ignores it unless the flag is on (absent / flag off => byte-identical). Never free text, never a number.
    if own_secret is True:  # ORW-988: the player confided something about themself (only `true` crosses)
        req["ownSecret"] = True
    if isinstance(heard_about_me, dict) and heard_about_me.get("nature") in ("targeting", "betrayal"):
        req["heardAboutMe"] = {k: v for k, v in heard_about_me.items() if k in ("nature", "from")}
    # 0212 / ORW-1340: a vote pact put to the room ({target: a houseguest id, from?: the proposer's id}). Forwarded ONLY when well-formed; the engine checks the vote is live and the target is a nominee, decides who
    # agrees and who keeps it, and ignores it when ORWELL_BLOC_PACT=0 (absent / flag off => byte-identical). Never free text, never a number.
    if isinstance(pact, dict) and isinstance(pact.get("target"), str) and pact.get("target"):
        req["pact"] = {k: v for k, v in pact.items() if k in ("target", "from") and isinstance(v, str) and v}
    # ORW-586 / 0187: a TYPED promise the scene carried ({what: a closed promise kind, from?: the promiser's id, subject?: who it concerns}). Forwarded ONLY when well-formed; the engine validates the ids and presence again,
    # judges kept or broken itself, and ignores it unless ORWELL_PROMISE_TERMS is on (absent / flag off => byte-identical). Never free text, never a number.
    if isinstance(promise, dict) and isinstance(promise.get("what"), str) and promise.get("what"):
        req["promise"] = {k: v for k, v in promise.items() if k in ("what", "from", "subject") and isinstance(v, str) and v}
    # ORW-612 part C: the PLAYER'S own claim about a third person ({to, about, kind: a closed claim kind, object?}). Forwarded ONLY when well-formed; the engine re-validates, gives it its truth from its own records, and
    # ignores it unless ORWELL_PROMISE_TERMS is on (absent / flag off => byte-identical). Never free text, never a number.
    # ORW-1699: the player DENIES or explains a claim about THEMSELF to the houseguest who holds it ({to, denies: true, kind?: a closed claim word}). Forwarded ONLY when well-formed; the engine finds the claim, weighs the denial and ignores it when there is none.
    if isinstance(statement, dict) and statement.get("denies") is True and isinstance(statement.get("to"), str) and statement.get("to"):
        _deny = {"to": statement["to"], "denies": True}
        if isinstance(statement.get("kind"), str) and statement.get("kind"):
            _deny["kind"] = statement["kind"]
        req["statement"] = _deny
    elif isinstance(statement, dict) and all(isinstance(statement.get(k), str) and statement.get(k) for k in ("to", "about", "kind")):
        req["statement"] = {k: v for k, v in statement.items() if k in ("to", "about", "kind", "object") and isinstance(v, str) and v}
    # 0203 / ORW-646: the player owns a lie (`retracts`) or tells an ally about a lie told to someone else (`tellsAbout`): no kind, no claim id. Forwarded ONLY when well-formed; the engine finds the lie itself and drops a mismatch.
    elif isinstance(statement, dict) and isinstance(statement.get("to"), str) and statement.get("to") and (statement.get("retracts") is True) != isinstance(statement.get("tellsAbout"), str):
        _clean = {"to": statement["to"]}
        if isinstance(statement.get("about"), str) and statement.get("about"):
            _clean["about"] = statement["about"]
        if statement.get("retracts") is True:
            _clean["retracts"] = True
        elif statement.get("tellsAbout"):
            _clean["tellsAbout"] = statement["tellsAbout"]
        if "retracts" in _clean or "tellsAbout" in _clean:
            req["statement"] = _clean
    return await _call("recordInteraction", req, user=user)


async def surface_information(information: str, pathway: str, expected_beat_seq: int | None = None, user: str | None = None) -> dict:
    """Surface a fact into this user's player knowledge via a named in-game pathway
    (e.g. "overheard", "told-by:npc:2"). 0065 Part A — an optional `expected_beat_seq` CAS token is
    threaded in only when provided (absent ⇒ identical request to today)."""
    req: dict = {"entity": "player", "fact": {"content": information}, "pathway": pathway}
    if expected_beat_seq is not None:
        req["expectedBeatSeq"] = expected_beat_seq
    return await _call("surfaceInformationTo", req, user=user)


async def game_status(user: str | None = None) -> dict:
    """Vault-free public ceremony status for the status panel: week/phase/HOH/nominees/veto.

    `veto` carries `{holder, used, players}` — `players` is the drawn six (E35: who plays the
    Power of Veto this week), empty before the chip draw runs, so a narrator names the real field
    instead of inventing who competes.
    """
    # ORW-396: a status read is a poller-class call - the POLL timeout (no retry on timeout), never the 30 s default x 3 tries that outlasted the 45 s middleware.
    return await _call("gameStatus", {}, user=user, timeout=_POLL_TIMEOUT)


async def get_game_state_polled(user: str | None = None, timeout: float | None = None) -> dict:
    """ORW-166: :func:`get_game_state` for the HUD POLLERS only - a <=400 ms-old, single-flight, per-user, mutation-invalidated copy
    (``engine_read_cache``). The chat framing path keeps calling :func:`get_game_state` directly, so the narrator reads state exactly as fresh as its own turn."""
    return await engine_read_cache.read("getGameState", user, lambda: get_game_state(user=user, timeout=timeout),
                                  timeout_class=timeout if timeout is not None else _FRAMING_TIMEOUT)


async def game_status_polled(user: str | None = None) -> dict:
    """ORW-166: :func:`game_status` for the HUD pollers (same cache contract as :func:`get_game_state_polled`)."""
    return await engine_read_cache.read("gameStatus", user, lambda: game_status(user=user), timeout_class=_POLL_TIMEOUT)


async def state_delta(since_beat_seq: int | None = None, user: str | None = None) -> dict:
    """0065 Part E — the beatSeq-keyed DELTA: what changed since the caller's last-seen `beatSeq`.

    Returns ``{ beatSeq, events:[{id,ts,type,content}], changes?:{field:{from,to}}, finishedChanged?,
    winner?, board, fullRefresh }`` — Vault-free by construction (the same closed-set ceremony fields
    the full projection already exposes). ``fullRefresh`` is true when the engine cannot compute an
    incremental delta (no/odd `sinceBeatSeq`, a restart) — the FE then leaves the full context alone.
    The model never sees the token; the FE holds the last-seen `beatSeq` and passes it here."""
    args: dict = {}
    if since_beat_seq is not None:
        args["sinceBeatSeq"] = since_beat_seq
    return await _call("stateDelta", args, user=user)


async def beat_log(since_beat_seq: int, user: str | None = None, timeout: float | None = None) -> dict:
    """ORW-439 - which engine tool caused each beatSeq bump after `since_beat_seq`.

    Returns ``{ beatSeq, bumps:[{seq, tool, at}], truncated }``: tool NAMES, counter values and timestamps only (the engine's diagnostic
    ring; in memory there, never saved). A pure read: it commits and bumps nothing. An engine without the tool raises
    :class:`EngineToolError`; the caller decides what that means (the sync ledger leaves its alarm as it was). QUIET: one attempt, no
    retry or restart wait, and it never records, clears or marks anything the player's health banner reads."""
    return await _call("beatLog", {"sinceBeatSeq": int(since_beat_seq)}, user=user, timeout=timeout, quiet=True)


async def get_visible_state(user: str | None = None) -> dict:
    """The player's own visible projection: witnessed events + things they know for certain."""
    return await _call("getVisibleStateFor", {}, user=user)


async def render_scene(mode: str | None = None, user: str | None = None) -> dict:
    """Ask the engine to narrate the current moment from the VISIBLE projection only
    (`mode="dialogue"` for NPC dialogue, otherwise scene narration). Vault-free."""
    args: dict = {}
    if mode:
        args["mode"] = mode
    return await _call("renderScene", args, user=user)


async def social_read(target: str | None = None, user: str | None = None) -> dict:
    """An honest, Vault-free read of the room (or a single houseguest by id). May hint at
    tension the player could plausibly perceive; never names off-screen events."""
    args: dict = {}
    if target:
        args["target"] = target
    return await _call("socialRead", args, user=user)


async def ask_producers(question: str, user: str | None = None) -> dict:
    """Player-level interrogation of the producers. Answers from visible state only — never
    confirms or denies Vault content (the Vault Wall holds even here)."""
    return await _call("askProducers", {"question": question}, user=user)


async def end_of_session_summary(user: str | None = None) -> dict:
    """Confirm only that an updated save exists for this user (no Vault content)."""
    return await _call("endOfSessionSummary", {}, user=user)


async def advance_game(expected_beat_seq: int | None = None, idempotency_key: str | None = None, user: str | None = None, toast_batches: int | None = None) -> dict:
    """Advance the weekly loop by one beat (HOH→noms→veto→ceremony→eviction→finale).
    NPC beats resolve automatically; returns the beat event, any pending player decision,
    and the public status. Vault-free.

    0065 — both optional sync-spine fields are threaded in ONLY when provided: `expected_beat_seq`
    (Part A compare-and-swap; a stale token ⇒ 409 `stale-beat`) and `idempotency_key` (Part B
    at-most-once; a replayed key returns the original AdvanceView without advancing again). Absent ⇒
    the request is byte-identical to today (the FE owns per-turn token capture + key minting — that
    wiring is sequenced after this engine slice)."""
    args: dict = {}
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    if idempotency_key is not None:
        args["idempotencyKey"] = idempotency_key
    if toast_batches is not None and toast_batches > 1:
        args["toastBatches"] = int(toast_batches)  # ORW-997: a watch-only toast circle flows several batches in one advance
    return await _call("advanceGame", args, user=user)


async def submit_decision(decision: dict, expected_beat_seq: int | None = None, idempotency_key: str | None = None, user: str | None = None) -> dict:
    """Resolve the player's pending decision (nominations / use veto / replacement /
    eviction vote) and continue the loop. `decision` is the validated payload.
    For a confirmed self-eviction (0061), `decision` is {"kind": "self-evict", "confirmed": True}.

    0065 — `expected_beat_seq` (Part A CAS) and `idempotency_key` (Part B at-most-once) are merged
    into the decision payload ONLY when provided; absent ⇒ identical to today."""
    payload = dict(decision or {})
    if expected_beat_seq is not None:
        payload["expectedBeatSeq"] = expected_beat_seq
    if idempotency_key is not None:
        payload["idempotencyKey"] = idempotency_key
    try:
        return await _call("submitDecision", payload, user=user)
    except EngineToolError as e:
        # ORW-1063: the engine REFUSES a decision it cannot record (kind mismatch, garbled answer, unconfirmed leave, nothing open) with
        # "decision refused (<reason>)". Count each refusal in the sync ledger's belt counters (reason names only), then re-raise so the
        # relay (card, socket, model tool) surfaces the refusal and the card stays open. Nothing is cached for it (the engine throws before any key is stored).
        _m = re.search(r"decision refused \(([a-z-]+)\)", str(e))
        if _m:
            try:
                from src.orwell_sync_ledger import note_belt as _note_belt
                _note_belt(user, "decision-refused-" + _m.group(1))
            except Exception:  # pragma: no cover - telemetry must never hurt the app
                pass
        raise


async def request_self_eviction(user: str | None = None) -> dict:
    """Self-eviction step 1 (0061): the player expressed an OOC intent to LEAVE/quit — raise the
    confirmation (names the irreversible stakes) and change NO state. The house never hears it; nothing
    evicts until the player explicitly confirms via submit_decision({"kind":"self-evict","confirmed":True})."""
    return await _call("requestSelfEviction", {}, user=user)


async def raise_spectator_choice(user: str | None = None) -> dict:
    """E-1 (2026-11-04): a WATCHING pre-jury evictee asks to switch to SKIP — re-raise the spectator-choice CARD so they confirm on it (card-only binding intact; skip is
    irreversible: a typed engine refusal in skip mode / with nothing to raise)."""
    return await _call("raiseSpectatorChoice", {}, user=user)


async def cancel_self_eviction(user: str | None = None) -> dict:
    """Self-eviction cancel (0061): the player decided to stay — clear the confirmation; they remain
    ACTIVE and in the house, unchanged."""
    return await _call("cancelSelfEviction", {}, user=user)


async def turn_in(expected_beat_seq: int | None = None, idempotency_key: str | None = None, user: str | None = None) -> dict:
    """ADR 0006 — the player's bedtime lever: the player CHOOSES to turn in for the night. The ENGINE
    ends their night (folding the hidden, bounded rest penalty — never a number crosses the wall),
    rolls the house to the next morning, and returns an AdvanceView that MAY carry a Vault-free
    ``dailyRecap`` (0102) for the day that just closed. A no-op AdvanceView when the in-game clock
    isn't running, the game is over, or the player has left.

    0065 — a mutating PROGRESSION, so it threads the SAME optional sync-spine fields as ``advance_game``:
    ``expected_beat_seq`` (Part A CAS; a stale token ⇒ 409 ``stale-beat``, refused before any mutation)
    and ``idempotency_key`` (Part B at-most-once; a replayed key returns the original view WITHOUT
    re-ending the night — so a retried/duplicate model call can't re-stamp the rest penalty). Both are
    merged in ONLY when provided; absent ⇒ byte-identical to the pre-0065 call (the engine ignores any)."""
    args: dict = {}
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    if idempotency_key is not None:
        args["idempotencyKey"] = idempotency_key
    return await _call("turnIn", args, user=user)


async def nap(hours: float | None = None, expected_beat_seq: int | None = None, idempotency_key: str | None = None, user: str | None = None) -> dict:
    """0148 (the player's nap): the ENGINE moves the clock by the slept span (cut at the evening and at a scheduled event coming due), lives the house unseen,
    and eases the sleep deficit the competition reads. ``hours`` is the player's own length (0.5-3; the engine rounds/clamps). Returns ``{"ok": false, "reason", "why"}``
    (no state change) when refused. A mutating lever, so it threads the SAME optional sync-spine fields as ``turn_in`` (CAS + at-most-once)."""
    args: dict = {}
    if hours is not None:
        args["hours"] = hours
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    if idempotency_key is not None:
        args["idempotencyKey"] = idempotency_key
    return await _call("nap", args, user=user)


async def hang_out(expected_beat_seq: int | None = None, max_beats: int | None = None, user: str | None = None, max_minutes: float | None = None, until_band_end: bool = False, until_clock: float | None = None, until_event: bool = False, bare_next: bool = False) -> dict:
    """"Hang out until X" - the player's safe fast-forward. The ENGINE runs up to 8 short (15-30 in-game minute) beats and decides
    the stop reason (``stopReason`` + Vault-free public ``detail``): the scheduled event coming due, the player being pulled,
    an NPC approaching, something observed, or bedtime. ``{"ok": false, "reason": ...}`` (no state change) when the flag/clock
    is off. FE-driven from the player's wait/chill intent - not a model lever."""
    args: dict = {}
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    if max_beats is not None:
        args["maxBeats"] = max_beats
    if max_minutes is not None:  # ORW-445: the player's own stated wait length (engine hard-caps at 180)
        args["maxMinutes"] = max_minutes
    if until_band_end:
        args["untilBandEnd"] = True
    if until_clock is not None:  # ORW-734a: the player's stated wall-clock time (0..24); the engine resolves it on its own clock
        args["untilClock"] = until_clock
    if until_event:  # ORW-1054: a wait for the next scheduled event runs to it in one call (the engine clamps the clock to it)
        args["untilEvent"] = True
    if bare_next:  # ORW-1089: a bare "next" with nothing due
        args["bareNext"] = True
    return await _call("hangOut", args, user=user)


async def player_tagline(user: str | None = None) -> dict:
    """A snarky, state-aware Big Brother one-liner for the homepage hero (0033). Vault-free;
    reflects the player's current public standing. Returns ``{"text": "..."}``."""
    return await _call("playerTagline", {}, user=user)


async def social_initiatives(user: str | None = None) -> dict:
    """Which houseguests want to approach the player now (0036/E60) — names + a coarse motive
    (bond | probe) the GM voices in its own words, so scenes start from either side. Vault-free
    (never a relationship number)."""
    return await _call("socialInitiatives", {}, user=user)


async def make_deal(with_id: str, kind: str, terms: str, leverage: dict | None = None,
                    traded_secret: dict | None = None, expected_beat_seq: int | None = None,
                    idempotency_key: str | None = None, user: str | None = None,
                    term: dict | None = None, direction: str | None = None, third: str | None = None,
                    parts: list | None = None, counters_offer: str | None = None) -> dict:
    """Record a player<->NPC deal (0039). The engine tracks and adjudicates it. 0065 Part A — an
    optional `expected_beat_seq` CAS token is threaded in only when provided (absent ⇒ identical to
    today).

    0093/0099 — optional `leverage` / `traded_secret` SecretLeverDescriptor dicts
    ({factId?, bluff?, subject?}), threaded in ONLY when provided (absent ⇒ byte-identical to the
    pre-0093/0099 shape). Forwarded OPAQUELY to the engine, which is the single authority on whether
    a held `factId` is legal, whether a bluff lands, and how the pressure/sweetener folds — the FE
    never interprets either field.

    A10 / #591 / R1c — an optional `idempotency_key` (0065 Part B, the fold-lever sibling of
    `record_interaction`'s) threads in ONLY when provided: a deal folds a hidden relationship impact AND
    creates state, so a stale-409 re-drive (the #591 retry + the CON-11 deferred-fold queue) must be
    at-most-once at the ENGINE — a repeat key returns the prior result without re-folding (#1305)."""
    args: dict = {"with": with_id, "kind": kind, "terms": terms}
    if direction in ("offer", "ask"):  # B55: who promises, for the active kinds only; absent => the engine defaults to the player's offer
        args["direction"] = direction
    if third:  # 0142: protect-third only - the third houseguest the partner swears not to move against
        args["third"] = third
    if counters_offer:  # ORW-614 (P-12): the id of the standing offer this deal answers with the player's own terms
        args["countersOffer"] = counters_offer
    if parts:  # 0142: package only - the two bundled promises [{kind, third?, terms?}]; the engine validates and gates each
        args["parts"] = parts
    if leverage is not None:
        args["leverage"] = leverage
    if traded_secret is not None:
        args["tradedSecret"] = traded_secret
    if term is not None:
        args["term"] = term  # 0109 — the engine validates/bounds it
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    if idempotency_key is not None:
        args["idempotencyKey"] = idempotency_key
    return await _call("makeDeal", args, user=user)


async def confide(npc_id: str, expected_beat_seq: int | None = None,
                  idempotency_key: str | None = None, user: str | None = None) -> dict:
    """Feature 0075 — the player presses an ally to confide. The engine is the single authority: it
    decides whether/how much they disclose and whether it's true or a lie, and records the disclosure
    as the player's knowledge via an in-game pathway. 0065 Part A — the optional `expected_beat_seq`
    CAS token threads in only when provided (absent ⇒ identical to today).

    A10 / #591 / R1c — the optional `idempotency_key` (0065 Part B) threads in only when provided: a
    confide folds the bond bump / lie ledger, so a stale-409 re-drive must be at-most-once at the
    ENGINE (#1305 — a repeat key returns the prior result without re-folding)."""
    args: dict = {"npcId": npc_id}
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    if idempotency_key is not None:
        args["idempotencyKey"] = idempotency_key
    return await _call("confide", args, user=user)


async def ask_juror(juror_id: str, expected_beat_seq: int | None = None,
                    idempotency_key: str | None = None, user: str | None = None) -> dict:
    """Feature 0129 slice 3 — the juror-player asks a fellow juror what they know. The engine is the single
    authority (it gates on the juror's bearing, picks one thing the juror legitimately holds, and records the
    telling through the told-by pathway); we only forward {jurorId}. Optional CAS token / at-most-once key
    thread in only when provided (absent ⇒ identical to the plain call)."""
    args: dict = {"jurorId": juror_id}
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    if idempotency_key is not None:
        args["idempotencyKey"] = idempotency_key
    return await _call("askJuror", args, user=user)


async def form_alliance(name: str, members: list, expected_beat_seq: int | None = None, user: str | None = None) -> dict:
    """Feature 0107 Phase A — the player NAMES an alliance with a set of houseguests. The engine is
    the single authority: membership is bond-gated (a proposed member joins only if their mutual bond
    with the player clears the floor; the unbonded decline), so this reports who ACTUALLY joined, not
    who was asked. 0065 Part A — the optional `expected_beat_seq` CAS token threads in only when
    provided (absent ⇒ identical to today)."""
    args: dict = {"name": name, "members": members}
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    return await _call("formAlliance", args, user=user)


async def join_alliance(alliance_id: str, expected_beat_seq: int | None = None, user: str | None = None, name: str | None = None, inviter: str | None = None) -> dict:
    """Feature 0107 Phase B — the player ACCEPTS an NPC's pitch and joins their named alliance. The
    engine is the single authority: only a live pitch (the player is `knownTo` but not yet a member)
    AND a close-enough bond with the founder lets them in — a cold "add me" is refused. 0065 Part A —
    the optional `expected_beat_seq` CAS token threads in only when provided."""
    args: dict = {"allianceId": alliance_id} if alliance_id else {}
    if inviter:
        args["inviter"] = inviter  # ORW-1178: the houseguest who invited the player and heard the yes; the engine joins the alliance they are really in (or founds one with them)
    if name:
        args["name"] = name  # ORW-509: the group's own name, authored by the narrator; the engine accepts it only under its naming rules
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    return await _call("joinAlliance", args, user=user)


async def expose_secret(fact_id: str | None = None, bluff: bool = False, subject: str | None = None,
                        expected_beat_seq: int | None = None, idempotency_key: str | None = None,
                        user: str | None = None) -> dict:
    """Feature 0093 — the player OUTS a secret they LEARNED to the house. The engine is the single
    authority: it validates the player actually holds `fact_id` (I3/Vault Wall — a non-learned fact is
    REJECTED, never invented here), resolves the bounded standing fold + exposer backlash, and records
    the exposure as a witnessed pathway event. A `bluff` (outing a secret the player does NOT hold, with
    `subject` naming who it's about) never reads the Vault — it's a pure gamble the engine adjudicates.
    0065 Part A — the optional `expected_beat_seq` CAS token threads in only when provided.

    A10 / #591 / R1c — the optional `idempotency_key` (0065 Part B) threads in only when provided: an
    exposure folds a house-wide standing hit AND spends the secret (one-shot), so a stale-409 re-drive
    (the #591 retry + the CON-11 deferred-fold queue) must be at-most-once at the ENGINE (#1305 — a
    repeat key returns the prior result without re-folding)."""
    args: dict = {}
    if bluff:
        args["bluff"] = True
        if subject is not None:
            args["subject"] = subject
    elif fact_id is not None:
        args["factId"] = fact_id
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    if idempotency_key is not None:
        args["idempotencyKey"] = idempotency_key
    return await _call("exposeSecret", args, user=user)


async def trade_secret(to_npc_id: str, fact_id: str | None = None, bluff: bool = False,
                       subject: str | None = None, ask_kind: str | None = None,
                       expected_beat_seq: int | None = None, idempotency_key: str | None = None,
                       user: str | None = None) -> dict:
    """Feature 0099 — the player TRADES a secret they LEARNED about a THIRD party to a recipient for a
    one-off concession. The engine is the single authority: it validates the player actually holds
    `fact_id` (I3/Vault Wall — a non-learned fact is REJECTED), values the secret TO THE RECIPIENT, and
    decides whether they bite. A `bluff` (offering a fabricated secret, `subject` naming who it's about)
    never reads the Vault. 0065 Part A — the optional `expected_beat_seq` CAS token threads in only when
    provided.

    A10 / #591 / R1c — the optional `idempotency_key` (0065 Part B) threads in only when provided: a
    struck trade folds the recipient warmth/sour AND burns the one-shot trade cap, so a stale-409
    re-drive (the #591 retry + the CON-11 deferred-fold queue) must be at-most-once at the ENGINE
    (#1305 — a repeat key returns the prior result without re-folding)."""
    args: dict = {"toNpcId": to_npc_id}
    if bluff:
        args["bluff"] = True
        if subject is not None:
            args["subject"] = subject
    elif fact_id is not None:
        args["factId"] = fact_id
    if ask_kind is not None:
        args["askKind"] = ask_kind
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    if idempotency_key is not None:
        args["idempotencyKey"] = idempotency_key
    return await _call("tradeSecret", args, user=user)


async def confront(npc_id: str, fact_id: str, expected_beat_seq: int | None = None,
                   user: str | None = None) -> dict:
    """Feature 0094 — the player CONFRONTS a houseguest over a fact they LEARNED. The engine is the
    single authority: it validates the player actually holds `fact_id` (I3/Vault Wall — a non-learned
    fact is REJECTED), classifies the cited belief, and resolves whether the confrontation lands —
    returning only Vault-free `{landed}` (never why). 0065 Part A — the optional `expected_beat_seq`
    CAS token threads in only when provided."""
    args: dict = {"npcId": npc_id, "factId": fact_id}
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    return await _call("confront", args, user=user)


async def call_in_favor(npc_id: str, ask: str | None = None, expected_beat_seq: int | None = None,
                        user: str | None = None) -> dict:
    """Feature 0142 — the player CALLS IN a favor a houseguest owes them (they kept a deal). The engine prices
    whether it is honored and returns the Vault-free `{honored, kind, narratable}`; null (None) when no favor is owed."""
    args: dict = {"npcId": npc_id}
    if ask:
        args["ask"] = ask
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    return await _call("callInFavor", args, user=user)


async def ask_to_talk_alone(npc_id: str, room: str | None = None, private: bool | None = None,
                            expected_beat_seq: int | None = None, user: str | None = None, invited: bool | None = None, alone: bool | None = None, about: list | None = None) -> dict:
    """ORW-727b - the player asks a houseguest for a private word, or to come over. The engine picks the room, asks the
    houseguest's own consent and places both; returns the Vault-free `{outcome, room?, roomName?}` (never a reason or a number);
    null (None) pre-game or for an unknown houseguest."""
    args: dict = {"npcId": npc_id} if npc_id else {}
    if alone:
        args["alone"] = True  # ORW-1167: the player goes off on their own; the engine picks an empty private room and keeps everyone else out
    if room:
        args["room"] = room
    if private is not None:
        args["private"] = bool(private)
    if about:
        args["about"] = [str(x) for x in about if x]  # ORW-1604: whom the private word is about (the engine keeps that one out of the talk)
    if invited:
        args["invited"] = True  # ORW-1174: the houseguest in the player's room just invited the player along: their invitation is their consent
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    return await _call("askToTalkAlone", args, user=user)


async def ask_for_privacy(npc_ids: list | None = None, expected_beat_seq: int | None = None, idempotency_key: str | None = None, user: str | None = None, stay: bool = False) -> dict:
    """ORW-1523 - the player asks whoever walked in for some privacy. Each one decides in the engine; returns the Vault-free `{outcome, answers: [{id, name, left}]}`, or None when no game is being played."""
    args: dict = {}
    if npc_ids:
        args["npcIds"] = list(npc_ids)
    if stay:
        args["stay"] = True  # ORW-1603: the player asked their partner to stay (the turn reading's `asksToStay`)
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    if idempotency_key:
        args["idempotencyKey"] = idempotency_key
    return await _call("askForPrivacy", args, user=user)


async def dispose_ask(npc_id: str, topic: str, subject: str | None, user: str | None = None, expected_beat_seq: int | None = None, idempotency_key: str | None = None) -> dict:
    """ORW-1293 (TC-3.5): the player's question to a houseguest, answered by the engine before the settle. What the houseguest says travels in the world block; this returns only a receipt
    `{outcome: answered|refused, reason?}`, or None outside a world-first message."""
    args: dict = {"npcId": str(npc_id), "topic": str(topic)}
    if subject is not None:  # a vote question names nobody
        args["subject"] = str(subject)
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    if idempotency_key:
        args["idempotencyKey"] = idempotency_key
    return await _call("disposeAsk", args, user=user)


async def dispose_promise(what: str, to: list, subject: str | None = None, text: str | None = None, conditional: bool = False,
                          expected_beat_seq: int | None = None, idempotency_key: str | None = None, user: str | None = None) -> dict:
    """ORW-1294 (TC-3.6): the player's promise, disposed by the engine at once. The engine takes who heard it from its own earshot read and refuses a conditional;
    returns the Vault-free `{outcome: recorded|refused, reason?, what, to, heardBy}` (names only); null pre-game."""
    args: dict = {"what": what, "to": list(to)}
    if subject:
        args["subject"] = subject
    if text:
        args["text"] = text[:400]
    if conditional:
        args["conditional"] = True
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    if idempotency_key:
        args["idempotencyKey"] = idempotency_key
    return await _call("disposePromise", args, user=user)


async def accuse_tie(a_id: str, b_id: str, expected_beat_seq: int | None = None,
                     user: str | None = None) -> dict:
    """Feature 0095 — the player accuses two houseguests of a PRE-SHOW tie. The engine checks whether
    a real connection exists (never invented or confirmed FE-side) and returns only Vault-free
    `{landed}` — a miss is indistinguishable from an ordinary wrong guess. 0065 Part A — the optional
    `expected_beat_seq` CAS token threads in only when provided."""
    args: dict = {"aId": a_id, "bId": b_id}
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    return await _call("accuseTie", args, user=user)


async def season_recap(user: str | None = None) -> dict:
    """The season's public arc from the event record (0048) — Vault-free, any time."""
    return await _call("seasonRecap", {}, user=user)


async def hall_of_fame(user: str | None = None) -> dict:
    """0208 B3: the player's finished seasons, kept per user outside any game (public facts only). Never mints a sandbox:
    a user with no game is refused by the engine's known-user gate (`no_game`), which the caller reads as an empty hall."""
    return await _call("hallOfFame", {}, user=user)


async def player_receipts(user: str | None = None) -> list:
    """#1800 — candidate contradictions drawn ONLY from the player's own record. Vault-free."""
    return await _call("playerReceipts", {}, user=user)


async def player_dossier(subject_id: str | None = None, user: str | None = None) -> dict:
    """#1793 — the player's own Diary-Room reads grouped per houseguest (optionally one). ``{}`` when
    the dossier is off. Vault-free: the player's words only."""
    args: dict = {"subjectId": subject_id} if subject_id else {}
    return await _call("playerDossier", args, user=user)


async def season_retrospective(user: str | None = None):
    """The post-season Vault unsealing (0048): the FINISHED season's hidden story, or ``None``
    while a season is live (the gate is the engine's terminal state, never a prompt)."""
    return await _call("seasonRetrospective", {}, user=user)


async def daily_recap(user: str | None = None):
    """The most recently CLOSED in-game day's 'day in review' digest (0102) — Vault-free,
    reproducible. Usually delivered inline on ``turnIn``'s result; this re-fetches the same
    day's digest. Returns ``None`` before any day has closed."""
    return await _call("dailyRecap", {}, user=user)


async def world_snapshot_view(user: str | None = None):
    """Feature 0062: the move-in zeitgeist snapshot — Vault-free public flavor
    (screen, music, sports, news, internet, mood) plus an offscreenPrompt meant to
    inform off-screen scene prose. Returns {} when no snapshot has been captured
    (pre-game / early casting)."""
    return await _call("worldSnapshotView", {}, user=user)


async def npc_voice(npc_id: str, user: str | None = None):
    """The knowledge-bounded voicing projection for one active houseguest (B65) — persona,
    room/co-presence, what THEY know/suspect, organic stances. ``None`` for unknown/departed."""
    res = await _call("npcVoice", {"id": npc_id}, user=user)
    _note_tells(user, res)
    return res


async def sealed_from_house(user: str | None = None):
    """A0 knowledge-wall manifest — the player's private disclosures sealed from the house (most
    sharply the Diary-Room entries, `knownTo` empty). Vault-free (the player's OWN knowledge). The
    narration guard reads it to strip any line that puts sealed content in a houseguest's mouth.
    Returns a list of ``{content, knownTo}``; ``[]`` pre-game or when nothing is sealed."""
    return await _call("sealedFromHouse", {}, user=user)


async def knowledge_scope_manifest(user: str | None = None):
    """ADR 0019 Layer 3 knowledge-scope manifest — every distinctive fact held by a BOUNDED subset of
    the house, each with its complete pathway-holder set (houseguest names). Vault-free (the legitimate
    witnessed-or-told layer). The narration guard reads it to drop any line in which a houseguest voices
    a fact no in-game pathway gave them (the room-to-room asymmetry: the player told B, A must not
    recall it). Returns a list of ``{content, knownTo}``; ``[]`` pre-game or when nothing is bounded."""
    return await _call("knowledgeScopeManifest", {}, user=user)


async def record_card_repair(houseguest_id: str, repairs: list, user: str | None = None) -> dict:
    """ORW-1490: mend one houseguest's public card text in a dealt season (an empty list asks only for the trait codes)."""
    return await _call("recordCardRepair", {"houseguestId": houseguest_id, "repairs": repairs}, user=user)


async def record_look_extras(houseguest_id: str, look: dict, user: str | None = None) -> dict:
    """ORW-369 (the running-season portrait upgrade): store ONE existing houseguest's ``wardrobe`` (2-3 short
    pieces) and ``onCamera`` line and ``photoHair`` through the look-only engine tool. Merges only those three cleaned fields into the
    public physical facet (same closed-facet guard as recordCastProfile); touches no other field and not the
    narrator's appearance string. ``look["clear"]`` (a list of those three field names) clears stale fields. Answers ``{accepted, fields, reason?}``. Public fields only; Vault-free."""
    args = {"houseguestId": houseguest_id}
    for k in ("wardrobe", "onCamera", "photoHair", "lookSignature", "style"):
        if look.get(k):
            args[k] = look[k]
    if look.get("clear"):
        args["clear"] = [c for c in look["clear"] if c in ("wardrobe", "onCamera", "photoHair", "lookSignature")]
    return await _call("recordLookExtras", args, user=user)


async def room_canon_of(room_id: str, user: str | None = None) -> dict:
    """ORW-1311 (TC-5.1): the room's established details as ``{entries: [{id, text}]}`` (public canon, the same lines the Show Brief lists), so the extraction can name the one a new feature contradicts."""
    return await _call("roomCanonOf", {"roomId": room_id}, user=user)


async def record_room_canon(room_id: str, feature: str, user: str | None = None, contradicts: str | None = None) -> dict:
    """ORW-223 (Showrunner memory, canon ledger v1): write ONE narrated texture feature of a room BACK to the engine as
    append-only canon (``recordRoomCanon``). Sends exactly ``{roomId, feature}``; the engine re-validates the room, the
    120-char cap and the content fence (no events, outcomes, secrets, places, devices, relationships, numbers) and
    answers ``{accepted, reason?, entryId?}``. Vault-free; played games only."""
    args: dict = {"roomId": room_id, "feature": feature}
    if contradicts:
        args["contradicts"] = contradicts  # ORW-1311: the model's proposal (an established detail's id); the engine verifies it and answers contradicts-canon
    return await _call("recordRoomCanon", args, user=user)


#: ORW-1250 (step 5, R2): the message id the engine heard for each user's latest player message (``noteMessage``), kept so the end-of-turn recorder can name the SHOWN reply it belongs to. Memory only; a missing id means "skip".
_NOTED_MESSAGE_ID: dict = {}


def stash_noted_message_id(user: str | None, message_id: str | None) -> None:
    if message_id:
        if len(_NOTED_MESSAGE_ID) > 2000:
            _NOTED_MESSAGE_ID.clear()
        _NOTED_MESSAGE_ID[user or ""] = str(message_id)


def noted_message_id(user: str | None) -> str | None:
    return _NOTED_MESSAGE_ID.get(user or "")


async def record_texture(message_id: str, items: list, user: str | None = None) -> dict:
    """ORW-1250 / ORW-1317: hand a shown reply's items to the engine in one call (``recordTexture``). Sends exactly ``{messageId, items}``, each item ``{type, entry}``; the front end sends ``ownLife``
    (``{npcId, category, text}``). The engine re-validates each item, records at most once per message id, and answers ``{accepted, reason?, repeated?, results?}``. Vault-free; played games only."""
    return await _call("recordTexture", {"messageId": str(message_id), "items": list(items)}, user=user)


async def record_narration_use(text: str, user: str | None = None, mood_causes: dict | None = None, spoke: list | None = None) -> dict:
    """ORW-510 (live season memory): hand the VISIBLE narration of one finished turn back to the engine (``recordNarrationUse``). Sends exactly
    ``{text}`` (plus, when the turn's facts carried a mood cause, ``moodCauses`` and ``spoke``); the engine reads it (no model call), checks it against its short rolling record of what the narration already used, counts the
    repeats and folds it in. Answers ``{recorded, reason?, sentences?, repeated?, seasonLine?}`` (counts only). Vault-free; played games only."""
    args: dict = {"text": text}
    if mood_causes is not None and spoke is not None:  # ORW-735: the cause references the turn's facts carried + the ids with a spoken line in the reply (absent = nothing counted)
        args["moodCauses"] = mood_causes
        args["spoke"] = spoke
    return await _call("recordNarrationUse", args, user=user)


async def record_toasts_shown(names: list, user: str | None = None, phase: str = "final") -> dict:
    """ORW-1573: the houseguests the shown reply gave a champagne toast to (``recordToastsShown``). The engine decides who counts; answers ``{recorded}`` (and ``retracted`` when a final reading
    lets go of houseguests a draft reading held back, ORW-1616). ``phase`` is ``draft`` for a reply that may still change, ``final`` (the default) for the one the player was shown."""
    args: dict = {"names": list(names)}
    if phase == "draft":
        args["phase"] = "draft"
    return await _call("recordToastsShown", args, user=user)


async def record_held_assurance(from_id: str, kind: str, with_ids: list | None = None, user: str | None = None) -> dict:
    """ORW-1313 (TC-5.3): write a houseguest's casual assurance to the player that a draft's recordInteraction carried, once the one check passed the reply that voiced it
    (``recordHeldAssurance``). The engine re-validates, rolls its own sincerity and takes who heard it from its earshot read (the scene's named people when given). No beat."""
    args: dict = {"from": from_id, "kind": kind}
    if with_ids:
        args["withIds"] = [str(i) for i in with_ids]
    return await _call("recordHeldAssurance", args, user=user)


def open_ledger_args(entry: dict) -> dict:
    """The exact ``recordOpenLedger`` arguments for one cleaned open-ledger entry (shared by ``record_open_ledger`` and the ORW-1250 ``record_texture`` door, so the two never drift)."""
    args = {"text": entry["text"], "speaker": entry["speaker"], "addressedTo": list(entry["addressedTo"]), "kind": entry["kind"]}
    if entry.get("parties"):  # slice 2: a group pact (optional)
        args["parties"] = list(entry["parties"])
    if entry.get("about"):  # slice 2: who or what a claim concerns, free text (optional)
        args["about"] = entry["about"]
    if entry.get("due"):  # ORW-1177: a dated plan's day (today or tomorrow) and part of day; the engine counts the day itself
        args["due"] = dict(entry["due"])
    if entry.get("place"):  # ORW-1313: the room a houseguest invited the player to (the engine re-validates it)
        args["place"] = str(entry["place"])
    if entry.get("discreet") is True:  # ORW-1316: said aside, so the engine records only the speaker and those named as hearers
        args["discreet"] = True
    if entry.get("claim"):  # 0155 (ORW-330 slice 6): the structured claim, when the entry is one; the engine gives it its truth
        args["claim"] = dict(entry["claim"])
    return args


async def record_open_ledger(entry: dict, user: str | None = None) -> dict:
    """ORW-407 (open ledger, first slice): keep ONE commitment or claim made to or by the player, as free text
    (``recordOpenLedger``). Sends ``{text, speaker, addressedTo, kind}`` plus, when present, ``parties`` (a group pact) and ``about`` (free text); the engine re-validates, derives the
    witnesses from its own presence, de-duplicates, and answers ``{accepted, reason?, entryId?, duplicate?}``. Vault-free;
    played games only; changes no relationship number."""
    args = open_ledger_args(entry)
    return await _call("recordOpenLedger", args, user=user)


async def resolve_open_ledger(res: dict, user: str | None = None) -> dict:
    """ORW-407 slice 2: mark one open entry kept, broken or withdrawn, with a free-text note (``resolveOpenLedger``).
    Sends exactly ``{entryId, status, note}``; answers ``{accepted, reason?}``. Changes no relationship number."""
    return await _call("resolveOpenLedger", {"entryId": res["entryId"], "status": res["status"], "note": res["note"]}, user=user)


async def open_ledger_here(user: str | None = None) -> list:
    """ORW-407 slice 2: the still-open entries that matter to those here now (``openLedgerHere``); at most 5, ``[]`` pre-game."""
    out = await _call("openLedgerHere", {}, user=user)
    return out if isinstance(out, list) else []


async def whereabouts(user: str | None = None, search: bool = False, looking_for: str | None = None):
    """The Vault-free presence read (0049): the player's room, who is in it, and who is in each
    ADJACENT room — names only, never motives or non-adjacent rooms. ``None`` pre-game.
    ORW-386: ``search=True`` adds the house search (each houseguest's room + whether the player can walk in,
    or that they are asleep); the argument is sent only when true, so every other caller is unchanged.
    ORW-462: the search names a room only where the player can see; ``looking_for`` (a houseguest's name) asks the engine to always resolve THAT houseguest (behind an unlocked door, or told by a houseguest for the diary/HOH room)."""
    args: dict = {"search": True} if search else {}
    if search and looking_for:
        args["lookingFor"] = looking_for
    return await _call("whereabouts", args, user=user)


async def move_to(room: str, expected_beat_seq: int | None = None, user: str | None = None):
    """L21/L24: the player walks to a room they named — the engine moves them (it never auto-relocates
    a person) and returns the resulting whereabouts. No-op for an unknown room / pre-game. 0065 Part A —
    an optional `expected_beat_seq` CAS token is threaded in only when provided (absent ⇒ identical to
    today)."""
    args: dict = {"room": room}
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    return await _call("moveTo", args, user=user)


async def search_for_houseguest(name: str, max_legs: int | None = None, expected_beat_seq: int | None = None, idempotency_key: str | None = None, user: str | None = None, follow: bool = False):
    """ORW-934: the player is looking for a named houseguest. The engine walks the search leg by leg (one real step into a neighbouring room each, billing the clock, the house moving meanwhile) and returns
    ``{search: {target, outcome, reason, legs, minutes}, whereabouts, beatSeq}``. Nobody is teleported. Optional args are sent only when given."""
    args: dict = {"name": str(name)}
    if max_legs is not None:
        args["maxLegs"] = int(max_legs)
    if expected_beat_seq is not None:
        args["expectedBeatSeq"] = expected_beat_seq
    if idempotency_key:
        args["idempotencyKey"] = str(idempotency_key)
    if follow:
        args["follow"] = True  # ORW-1520: the player goes after them
    return await _call("searchForHouseguest", args, user=user)


async def move_houseguest(houseguest_id: str, room: str, user: str | None = None):
    """ADR 0009 — an ENGINE-AUTHORIZED NPC relocation: the engine moves houseguest ``houseguest_id`` into
    ``room`` in the OPEN occupancy (so the board agrees with the scene), never the calibration-neutral baseline,
    and only for a LEGAL move. Returns the HouseguestMoveResult ``{status: moved|noop|illegal, whereabouts}``.
    Nothing moves a houseguest from the narration any more (ORW-1288); the player's own movement stays ``move_to``. Vault-free."""
    return await _call("moveHouseguest", {"id": houseguest_id, "room": room}, user=user)


async def premiere_intros(user: str | None = None):
    """PREMIERE ONLY (#380): the meet-everyone progress — who's met + who's STILL to introduce before
    the first HOH, each with their OBSERVABLE public persona (Vault-free; no soul/number). ``None``
    outside the premiere."""
    return await _call("premiereIntros", {}, user=user)


async def mark_houseguest_met(houseguest_id: str, user: str | None = None, via: str | None = None):
    """PREMIERE ONLY (#380): mark a houseguest as INTRODUCED/met the instant they've introduced their
    public self. Idempotent; the engine tracks who's met so all 15 NPCs are met before the first HOH.
    Returns the updated meet-everyone progress (``None`` outside the premiere).

    #1318 — ``via="belt"`` marks it as the FE regex auto-belt catching a bare name in narration: it fills
    the meet-list (its anti-soft-lock job) but is NOT a genuine player-formed read, so it does NOT unlock
    the asymmetric first-power gate. Omit ``via`` (the default) for a genuine model-driven introduction the
    player was part of — that counts as a hot read. The engine defaults an absent value to ``player``."""
    args: dict = {"id": houseguest_id}
    if via is not None:
        args["via"] = via
    return await _call("markHouseguestMet", args, user=user)


async def finale_view(user: str | None = None):
    """The Vault-free in-progress finale projection (0037 §8.1): finalists, the current stage, and the
    votes revealed SO FAR — or ``None`` when no finale is staging. Never a lean/tally/manner or the
    pre-reveal winner. Used by the finale panel; the chat agent still drives the binding decisions."""
    return await _call("finaleView", {}, user=user)


async def diary_room(entry: str, user: str | None = None) -> dict:
    """Record the player's out-of-character Diary-Room entry (0036). The player's own knowledge,
    with no in-game pathway to any houseguest — never reaches the house."""
    return await _call("diaryRoom", {"entry": entry}, user=user)


async def get_portrait_prompt(houseguest_id: str, user: str | None = None) -> dict:
    """The Vault-free portrait prompt for ONE houseguest (0051) — used to regenerate a missing
    portrait. Returns ``{houseguestId, name, prompt}``; the engine builds it from public
    appearance facets + the per-season photorealistic style anchor (no hidden state crosses)."""
    return await _call("getPortraitPrompt", {"id": houseguest_id}, user=user)


#: ORW-1357: users whose NEXT noteMessage opts into the zone-aware reading (set by the web tier just before the call, consumed by it). A module flag, so the function's signature is unchanged.
_ZONE_AWARE_NEXT: set = set()


def mark_zone_aware(user: str | None) -> None:
    _ZONE_AWARE_NEXT.add(user or "")


async def note_reply_delivered(text: str, user: str | None = None) -> dict:
    """ORW-1160: the reply just reached the player (called at the one save point, after every check and redo). The engine records each houseguest move the narration made that this reply names as SHOWN
    (kept in the saved state), so the next brief does not announce it again; a move this reply never names stays unshown and is announced. No game fact changes and beatSeq does not move."""
    return await _call("noteReplyDelivered", {"text": str(text or "")}, user=user)


async def note_message(message_id: str, user: str | None = None, with_ids: list | None = None, world_first: bool = False) -> dict:
    """Announce ONE player message to the engine clock (per-message pacing): the engine steps
    the in-game clock one message-step, idempotent per ``message_id`` (a retry / two-window
    re-drive bills nothing). Returns ``{ accepted }``. Closed-set time only, no Vault.
    ORW-1159: ``with_ids`` names the houseguests of a scene fold still staged from the last reply; they are
    in the conversation, so the engine keeps them in the player's room through the tick this message steps.
    ORW-1247 (world first): ``world_first=True`` (only ever passed when ``settings.world_first_enabled()``) sends the per-turn opt-in ``worldFirst``; False sends nothing, so the request is exactly main's."""
    ids = [str(i) for i in (with_ids or []) if isinstance(i, str) and i]
    # ORW-1157: bed trades between houseguests are a live-game rule the web tier opts in to on every message (ORWELL_BED_TRADES=0 turns them off); headless and seeded drivers never pass it.
    _bed_trades = os.getenv("ORWELL_BED_TRADES", "1").strip().lower() not in ("0", "false", "off", "no")
    zone = (user or "") in _ZONE_AWARE_NEXT
    _ZONE_AWARE_NEXT.discard(user or "")
    return await _call("noteMessage", {"messageId": str(message_id), **({"withIds": ids} if ids else {}), **({"bedTrades": True} if _bed_trades else {}), **({"worldFirst": True} if world_first is True else {}), **({"zoneAware": True} if zone else {})}, user=user)


async def join_conversation(message_id: str, user: str | None = None, text: str | None = None, call_over: list | None = None, addressed: str | None = None, approach: str | None = None) -> dict:
    """ORW-1357: make the player's own zone follow what the player DID inside a zoned room, once per live player message, before the briefing is built. ``text`` is read only by the engine's own "walk over to X" parser;
    ``call_over`` are the houseguests the player calls over, ``addressed`` the one the message is addressed to (a name merely mentioned sets none). Zone only: never a room, no game time, no random draw.
    Returns ``{moved, zone, with, who?, refused?}``; idempotent per ``message_id``. Calling it also opts this message into the engine's zone-aware reading."""
    ids = [str(i) for i in (call_over or []) if isinstance(i, str) and i]
    args: dict = {"messageId": str(message_id)}
    if isinstance(text, str) and text.strip():
        args["text"] = text
    if ids:
        args["callOver"] = ids
    if addressed:
        args["addressed"] = str(addressed)
    if approach:
        args["approach"] = str(approach)  # ORW-1520
    return await _call("joinConversation", args, user=user)


async def summon_houseguest(houseguest_id: str, message_id: str, user: str | None = None):
    """ORW-1247 S9 (TC-2.10, world first only): the player called a houseguest who is in ANOTHER room, in the message announced with ``note_message(world_first=True)``. The engine decides whether they come
    (free and near: an arrival at this turn's settle; free and far: on the way, the arrival at the next settle; otherwise not coming, with only what the player could see or hear). Call BEFORE the settle.
    Returns ``{outcome, cue, lead?}`` or ``None`` when the rule does not apply. The answer reaches the narrator through the world block's ``summon`` field; nothing here is hidden state."""
    return await _call("summonHouseguest", {"id": str(houseguest_id), "messageId": str(message_id)}, user=user)


async def settle_world(message_id: str, user: str | None = None, world_first: bool = True, timeout: float | None = None) -> dict:
    """ORW-1247 (world first, S2): ask the engine to settle the world for ONE player message, once, after every engine write that comes before the narrator. Idempotent per ``message_id`` (a retry returns the
    stored view). Returns ``{ snapshotId, minutes, deferredApplied }``; ``snapshotId`` names the frozen view the prompt and the reply check both read. Public facts only, no Vault."""
    return await _call("settleWorld", {"messageId": str(message_id), **({"worldFirst": True} if world_first is True else {})}, user=user,
                       timeout=timeout if timeout is not None else _FRAMING_TIMEOUT)


async def turn_facts(snapshot_id: str, user: str | None = None, timeout: float | None = None) -> dict | None:
    """ORW-1247 (world first, S2): what ``settleWorld`` froze under ``snapshot_id``: ``{ snapshotId, room, here, awake, asleep, partOfDay, mustVoice }`` (ids, public facts only), or None when the engine no
    longer holds it (a restart: snapshots are memory-only). A pure read."""
    res = await _call("turnFacts", {"snapshotId": str(snapshot_id)}, user=user, timeout=timeout if timeout is not None else _FRAMING_TIMEOUT)
    return res if isinstance(res, dict) and res.get("snapshotId") else None


async def mark_competition_voiced(user: str | None = None) -> dict:
    """ORW-1189: at the END of a narrated turn, tell the engine the reply voiced every exit of the staged competition (persisted on the competition, so a restart keeps the told list). No clock step. Returns ``{ marked }``."""
    return await _call("markCompetitionVoiced", {}, user=user)


async def record_image_beat(houseguest_id: str, image_ref: str, user: str | None = None) -> dict:
    """Record a shown portrait/image as a player-witnessed beat (0051): recorded-or-it-didn't-
    happen. `imageRef` is the stored filename/URL the player saw. Player knowledge, never the Vault."""
    return await _call("recordImageBeat", {"houseguestId": houseguest_id, "imageRef": image_ref}, user=user)


# --- God Mode / admin channel (0016) --------------------------------------------------
# These cross the engine's ADMIN channel (/admin/call), not the player channel. The
# admin channel is STILL Vault-free by construction (the human can never read the Vault,
# even in God Mode — the spoiler wall). Callers MUST be gated to admins on the front-end
# side (the agent tools below are in _ADMIN_TOOLS); the engine isolates per user (0021).

async def _admin_call(name: str, args: dict | None = None, user: str | None = None) -> dict:
    """Invoke an admin/God-Mode tool over the engine's HTTP MCP transport, for `user`'s sandbox.
    Shares `_post_tool`'s semantics: structured engine errors raise :class:`EngineToolError`, real
    outages propagate as httpx errors, and failures feed the visible health banner."""
    engine_read_cache.invalidate(user)  # ORW-166: an admin tool may mutate (override, reset...): never serve a cached read across it
    try:
        res = await _post_tool("/admin/call", name, args, user)
        if name not in engine_read_cache.PURE_READS:
            _note_ledger_write(user, name, res)  # review of #2743: the admin channel is a second engine write seam; a God Mode `advanceToFinale` bumps beatSeq like any FE-owned write (the ledger's own lists decide what counts)
        return res
    finally:
        engine_read_cache.invalidate(user)


async def inspect_non_vault_state(user: str | None = None) -> dict:
    """God Mode: inspect non-Vault game state (never the Vault — walled even for admin)."""
    return await _admin_call("inspectNonVaultState", {}, user=user)


async def override_mechanic(mechanic: str, value, user: str | None = None) -> dict:
    """God Mode: override a non-Vault mechanic in the sandbox; returns updated non-Vault state."""
    return await _admin_call("overrideMechanic", {"mechanic": mechanic, "value": value}, user=user)


async def configure_game(settings: dict, user: str | None = None) -> dict:
    """God Mode: set non-Vault tunables (temperature/relationship config, reserve-twist COUNT —
    never twist CONTENT, which stays Vault-sealed)."""
    return await _admin_call("configure", settings or {}, user=user)


async def set_time_of_day(enabled: bool, user: str | None = None) -> dict:
    """ADR 0006: turn the in-game time-of-day clock + nightly sleep economy ON or OFF on the LIVE
    engine at runtime (no restart). The FE settings switch flips this; the engine holds a process-global
    override of the ORWELL_TIME_OF_DAY env default (reset on engine restart — re-applied on FE boot)."""
    return await _admin_call("setTimeOfDay", {"enabled": bool(enabled)}, user=user)


# B2 (G6 gap fix): the "living house" behavioral-fidelity layers (campaigns / trajectories /
# triggers / secretPacing / juryHouse / seededTieSurfacing / mythMaking / showrunner) — every
# field `setBehavioralFlags` accepts. Kept as the single name list so the FE route validates
# against the SAME set the engine's `requireShape` guard enforces (McpServer.ts), never a
# hand-duplicated copy that could drift.
BEHAVIORAL_FLAG_FIELDS = (
    "campaigns", "trajectories", "triggers", "secretPacing",
    "juryHouse", "seededTieSurfacing", "mythMaking", "showrunner",
)


async def get_behavioral_flags(user: str | None = None) -> dict:
    """B2: read the CURRENT resolved on/off state of every behavioral-fidelity flag for THIS
    user's sandbox (env default or a prior `set_behavioral_flags` override) — so an admin dial
    can render truthfully instead of only being able to write blind. Vault-free."""
    return await _admin_call("getBehavioralFlags", {}, user=user)


async def set_behavioral_flags(flags: dict, user: str | None = None) -> dict:
    """B2: turn one or more "living house" behavioral-fidelity layers ON or OFF on the LIVE
    engine at runtime (no restart) — the admin-tool consumer of `setBehavioralFlags`, previously
    unwired (gap-audit G6/#1840). Only recognized boolean fields (`BEHAVIORAL_FLAG_FIELDS`) are
    forwarded; an absent/unrecognized/non-boolean field is dropped rather than sent blind, so a
    malformed caller can never trip the engine's `requireShape` refusal. Resets on engine restart
    (the env default stands again) — there is no persisted re-apply-on-boot for this ops dial."""
    payload = {
        k: bool(v) for k, v in (flags or {}).items()
        if k in BEHAVIORAL_FLAG_FIELDS and isinstance(v, bool)
    }
    return await _admin_call("setBehavioralFlags", payload, user=user)


async def manage_sandbox(op: str | None = None, user: str | None = None) -> dict:
    """God Mode: sandbox lifecycle for THIS user's sandbox only (create | reset | save | load)."""
    args: dict = {}
    if op:
        args["op"] = op
    res = await _admin_call("manageSandbox", args, user=user)
    if op == "reset":
        _notify_season_reset(user)
    return res


# ── the engine PLAY-CLOCK, mirrored for LABELING only (2026-07-13 prod bundle audit) ──────────
# The engine's runtime `Clock` is a pure fixed-epoch `LogicalClock` (real-time purge 2026-07-10):
# it starts at 2026-01-01T00:00:00Z and advances ONE step per committed mutation — it NEVER reads
# wall time. sandboxHealth stamps (`lastAdvanceAt`, `faults[].when`) are therefore PLAY-CLOCK
# values that merely LOOK like epoch-milliseconds; rendering them as a wall-clock date ("Jan
# 2026") is a mislabel (the live bundle audit hit exactly this). These constants mirror
# `src/composition/runtime.ts` (LOGICAL_CLOCK_EPOCH_MS / LOGICAL_CLOCK_STEP_MS) so the FE can
# derive "beat N" for display — labeling only, never fed back to the engine.
PLAY_CLOCK_EPOCH_MS = 1_767_225_600_000
PLAY_CLOCK_STEP_MS = 60_000


def _play_clock_beat(ms) -> int | None:
    """The committed-mutation count ("beat") a raw play-clock stamp encodes, or None.
    Fail-soft: a bool / None / non-numeric / non-finite (``inf``/``nan`` → OverflowError or
    ValueError on ``int()``) stamp returns None rather than raising."""
    if isinstance(ms, bool):
        return None
    try:
        n = int(ms)
    except (TypeError, ValueError, OverflowError):
        return None
    return max(0, (n - PLAY_CLOCK_EPOCH_MS) // PLAY_CLOCK_STEP_MS)


def label_play_clock(health) -> dict:
    """Relabel the PLAY-CLOCK stamps in an engine ``sandboxHealth`` record so no FE surface
    (admin status tool result, health page, debug bundle) renders them as wall time.

    ``lastAdvanceAt`` (a raw LogicalClock ms) is replaced by ``lastAdvancePlayClock`` —
    ``{"beat": N, "playClockMs": <raw>, "label": "play-clock beat N"}`` — and each fault's
    ``when`` becomes ``whenPlayClock`` in the same shape. A ``playClock`` legend rides along
    whenever a stamp was relabeled. Purely presentational and fail-soft: a non-dict / already-
    labeled / stamp-free payload passes through unchanged. FE rendering only — the engine's
    clock and its wire shape are untouched."""
    if not isinstance(health, dict):
        return health
    out = dict(health)
    relabeled = False

    def _labeled(ms) -> dict:
        beat = _play_clock_beat(ms)
        return {"beat": beat, "playClockMs": ms,
                "label": f"play-clock beat {beat}" if beat is not None else "play-clock"}

    if "lastAdvanceAt" in out:
        raw = out.pop("lastAdvanceAt")
        out["lastAdvancePlayClock"] = _labeled(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else None
        relabeled = True
    faults = out.get("faults")
    if isinstance(faults, list):
        new_faults = []
        for f in faults:
            # Mirror the top-level branch: for EVERY dict fault carrying a `when` key, always POP
            # the raw wall-clock-looking key and set `whenPlayClock` to the labeled value when
            # numeric, else None. A non-numeric / date-like `when` must NEVER survive (that would
            # defeat the "never render as a date" invariant this feature enforces). Non-dict faults
            # and faults with no `when` pass through unchanged.
            if isinstance(f, dict) and "when" in f:
                f = dict(f)
                raw = f.pop("when")
                f["whenPlayClock"] = (
                    _labeled(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else None
                )
                relabeled = True
            new_faults.append(f)
        out["faults"] = new_faults
    if relabeled:
        out["playClock"] = {
            "epochMs": PLAY_CLOCK_EPOCH_MS,
            "stepMs": PLAY_CLOCK_STEP_MS,
            "note": ("fixed-epoch LogicalClock (one beat per committed mutation) — "
                     "NOT wall time; never render as a date"),
        }
    return out


async def sandbox_health(user: str | None = None) -> dict:
    """God Mode: Vault-free sandbox health for THIS user's sandbox (B58) — week/phase, last advance,
    integrity status, recent faults, circuit state. Metadata only, never game content or the Vault.

    2026-07-13: the engine's play-clock stamps are relabeled here (``label_play_clock``) — the ONE
    seam every FE consumer of this read shares (the admin ``sandboxHealth`` tool, the health page,
    the debug bundle) — so a LogicalClock value is never displayed as a wall-clock date."""
    return label_play_clock(await _admin_call("sandboxHealth", {}, user=user))


async def advance_to_finale(user: str | None = None) -> dict:
    """God Mode debug (L38): fast-forward THIS user's live season to a crowned winner — the engine
    drives the deterministic loop, auto-resolving the player's pending decisions with legal defaults,
    so the post-season retrospective (0048) unseals legitimately. Reads NO Vault and reveals nothing
    hidden — returns only the Vault-free summary ``{finished, winnerName, weeks, playerPlacement,
    started}``. The retrospective still opens ONLY post-finale through its own code-gated path; this
    just makes the season FINISH."""
    return await _admin_call("advanceToFinale", {}, user=user)


async def producer_vault(user: str | None = None) -> dict:
    """DEBUG — the owner-ruled OVERRIDE of mandate #2 (admin/God Mode is otherwise walled from the
    Vault). UNSEALS THIS user's LIVE hidden layer (off-screen scheming, NPC confessionals, secret
    threads/ties, the sealed reserve twists, and the real eviction ballots) for operator debugging,
    WITHOUT the post-season gate. Crosses the engine ADMIN channel as the out-of-band ``producerVault``
    capability (not an advertised tool); fired only behind an explicit FE "unseal". Returns the same
    scrubbed, name-resolved view as the post-season retrospective; ``{}``/null when no game exists.

    This DELIBERATELY surfaces Vault content — it is the one sanctioned LIVE reveal. Keep it behind the
    explicit unseal action; never wire it into any always-on/player surface."""
    return await _admin_call("producerVault", {}, user=user)


# 0121 R2 — the engine's boot-time behavioral-flags block (GET /health `flags`), cached from the health
# probe so the tool-schema layer can read a live feature flag (e.g. `dealDepth`) synchronously without its
# own async call. Empty until the first successful probe ⇒ every flag reads its default (False), which keeps
# the flag-gated makeDeal schema at its base kinds — flag-off requests are unchanged (the golden-path fixture this once mentioned was decommissioned 2026-07-21).
_ENGINE_FLAGS: dict = {}


def engine_flag(name: str, default: bool = False) -> bool:
    """A cached engine boot flag from GET /health `flags` (0121 R2). Default (unprobed / unknown) ⇒ False."""
    v = _ENGINE_FLAGS.get(name)
    return bool(v) if isinstance(v, bool) else default


async def _probe_health_once() -> dict:
    """ONE /health probe. ``{"ok": True}`` when the engine answers 200, else ``{"ok": False, "error": …}``.
    Raises on a transport outage so the retry loop can give a momentary blip another try."""
    r = await _shared_client().get(ENGINE_URL.rstrip("/") + "/health", timeout=5.0)
    if r.status_code == 200:
        # Cache the boot-flags block (0121 R2) — best-effort; a malformed body just leaves flags unchanged.
        try:
            flags = (r.json() or {}).get("flags")
            if isinstance(flags, dict):
                _ENGINE_FLAGS.update({k: bool(v) for k, v in flags.items() if isinstance(v, bool)})
        except Exception:
            pass
        return {"ok": True, "engineUrl": ENGINE_URL}
    if r.status_code in _TRANSIENT_STATUSES:
        # A gateway 502/503/504 on /health is a momentary blip — raise so we retry, not surface red.
        r.raise_for_status()
    return {"ok": False, "engineUrl": ENGINE_URL, "error": f"engine returned HTTP {r.status_code}"}


async def engine_health_detail() -> dict:
    """Engine reachability plus a human-readable reason when something is wrong — for VISIBLE
    front-end error reporting. ``{"ok": bool, "engineUrl": str, "error"?: str, "lastError"?: dict}``.
    ``ok`` reflects the engine process answering /health; ``lastError`` additionally reports a RECENT
    failed tool call (a technical problem while the engine is up — e.g. a corrupt-save 500), with
    ``{tool, kind, error, ageSeconds}``. ``reconnecting`` is true while a recent transient outage is
    being retried (the banner renders a soft "reconnecting…" rather than a hard red). Never raises."""
    detail: dict
    last_exc: Exception | None = None
    for attempt in range(_RETRY_ATTEMPTS + 1):
        try:
            detail = await _probe_health_once()
            break
        except Exception as e:  # failsoft-ok: expected-empty (this IS the health reporter — a probe failure is REPORTED as {ok:False,error} to the FE banner, not swallowed)
            last_exc = e
            if isinstance(e, _NEVER_SENT_ERRORS):
                _note_engine_unreachable()  # ORW-404: the probe alone (an idle player) also establishes an outage
            if attempt < _RETRY_ATTEMPTS and _is_transient(e):
                if not (isinstance(e, _NEVER_SENT_ERRORS) and _engine_down()):
                    _mark_reconnecting()  # (not while a real outage is already established)
                await asyncio.sleep(_RETRY_BACKOFF_S * (2 ** attempt))
                continue
            # Connection refused / DNS / timeout after retries: the most common real failure
            # (engine not running, or a wrong ORWELL_ENGINE_MCP_URL). Report the concrete reason.
            detail = {"ok": False, "engineUrl": ENGINE_URL, "error": f"{type(e).__name__}: {e}"}
            break
    if detail.get("ok"):
        _clear_reconnecting()  # the engine answered — any reconnecting state is over
        _clear_engine_down()   # ... and so is any outage (ORW-404)
    _ir = integrity_refusal(None) or next((integrity_refusal(k if k != "__anon__" else None) for k in list(_INTEGRITY_REFUSAL)), None)
    if _ir:
        detail["integrityRefusal"] = {  # ORW-321: RED - the engine's checkpoint is refusing turns (Vault-free: kinds + an invariant name)
            "red": True, "tool": _ir["tool"], "kinds": _ir["kinds"], "invariant": _ir["invariant"],
            "count": _ir["count"], "ageSeconds": int(time.time() - _ir["last"]),
        }
    le = last_engine_error()
    if le:
        detail["lastError"] = {
            "tool": le["tool"], "kind": le["kind"], "error": le["error"],
            "ageSeconds": int(time.time() - le["ts"]),
        }
    # A momentary outage being retried: a SOFT state, distinct from a hard red. The banner can show
    # "reconnecting…" and recover quietly when the engine answers again.
    if reconnecting():
        detail["reconnecting"] = True
    # G8: while createCharacter is in flight, a slow/timed-out probe is casting being finalized,
    # not an outage — the banner renders an in-fiction holding line instead of red.
    if creating_in_flight():
        detail["busy"] = "creating"
    return detail


async def engine_health() -> bool:
    """True if the engine HTTP MCP server answers /health."""
    return bool((await engine_health_detail()).get("ok"))


# ── D3/E66: the last-seen pending decision, per user ─────────────────────────
# Every AdvanceView flows through this server (the agent's advanceGame/
# submitDecision tools and the /api/orwell/decision route), so caching the last
# `pending` here lets GET /api/orwell/status re-arm the decision card after a
# reload WITHOUT any poll ever advancing the game (ADR 0003: progressing is an
# explicit act). The cache holds the engine's own Vault-free legal-options view,
# nothing more; it clears whenever an AdvanceView shows no pending.
_LAST_PENDING: dict = {}


def remember_pending(view, user=None) -> None:
    """Record (or clear) the pending decision from any AdvanceView-shaped dict.

    The cache mirrors the engine's `pending` so GET /api/orwell/status can re-arm the
    decision card after a reload WITHOUT a poll ever advancing the game. It is the route's
    OMIT-fallback: the status route trusts a PRESENT `pending` (including null) as engine
    truth and only falls back to this cache when the engine response OMITS the key entirely
    (an older engine). So the three cases are distinct (F5):

      * present & truthy → UPDATE the cache (a real pending decision to re-arm);
      * present & null/None → CLEAR the cache (the engine says "no pending" — the prior
        card is resolved; keeping it would re-surface a stale card on reload);
      * key ABSENT → KEEP the prior cache (an old engine that never exposed `pending` — the
        route's omit-fallback still serves the last-seen card).

    The earlier cut popped on any falsy `view.get("pending")`, which conflated absent with
    null — harmless for the route, but it meant an explicit `pending: null` and a missing key
    were indistinguishable here. The distinction matters for the clear-on-submit safety in the
    decision route (a successful submit returns `pending: null` ⇒ this clears; a result that
    happens to OMIT the key must NOT silently keep a stale card — see clear_pending).

    ONE deliberate exception to "absent ⇒ keep": a LIFECYCLE result (a createCharacter /
    manageSandbox casting card or a refused-restart GameStateView) carries no `pending` field
    by construction, yet the restart-door call sites pass it here SPECIFICALLY to wipe the prior
    season's stale card (D3/E66 restart-door hygiene). Those views are recognizable by their
    lifecycle markers (`started` / `characterType` / `createRefused` / `castingCard`); when we
    see one, an absent `pending` means CLEAR, not keep. A decision/advance/status view that an
    old engine returned without a `pending` key has none of those markers, so its omit-fallback
    still keeps the last-seen card."""
    try:
        if not isinstance(view, dict):
            return
        key = user or ""
        if "pending" not in view:
            # A lifecycle/restart-door view (casting card / refused restart) carries no `pending`
            # but is passed here to CLEAR the prior season's card — honor that intent. Anything
            # else that merely omits `pending` (an old engine's advance/status view) is KEPT so the
            # route's omit-fallback can still re-arm the last-seen card.
            if any(k in view for k in ("started", "characterType", "createRefused", "castingCard")):
                _LAST_PENDING.pop(key, None)
            return
        pending = view.get("pending")
        if pending:
            _LAST_PENDING[key] = pending  # present & truthy: a real card to re-arm
        else:
            _LAST_PENDING.pop(key, None)  # present & null/None: the engine says "no pending"
    except Exception:
        pass


def clear_pending(user=None) -> None:
    """Unconditionally drop the cached pending decision for a user (F5 clear-on-submit safety).

    `remember_pending` now KEEPS the cache when a view OMITS the `pending` key, so a path that
    KNOWS the card is resolved (e.g. a successful decision submit whose result happens not to
    carry `pending`) must clear explicitly rather than rely on the omit-fallback — otherwise a
    stale card could re-arm on the next status reload."""
    _LAST_PENDING.pop(user or "", None)


def last_pending(user=None):
    """The last pending decision this server saw for the user (or None)."""
    return _LAST_PENDING.get(user or "")


_MEETING_READ: dict = {}  # ORW-1300: user -> (client message id, the house meeting the reading says the player calls)


def note_meeting_read(user: str | None, client_msg_id: str | None, meeting: dict | None) -> None:
    """ORW-1300: the turn's reading says the player calls a house meeting. The engine call for THIS message (`move:<id>`) carries it; no reading, or no meeting, leaves nothing and no meeting is held."""
    key = user or ""
    if client_msg_id and isinstance(meeting, dict):
        _MEETING_READ[key] = (str(client_msg_id), meeting)
    else:
        _MEETING_READ.pop(key, None)


def _meeting_for(user: str | None, idempotency_key: str | None) -> dict | None:
    got = _MEETING_READ.get(user or "")
    if got and idempotency_key and idempotency_key == f"move:{got[0]}":
        return got[1]
    return None


_SOURCE_READ: dict = {}  # ORW-1678: user -> (client message id, the reading's source ask/answer for that message)


def note_source_read(user: str | None, client_msg_id: str | None, source: dict | None) -> None:
    """ORW-1678 (0151): the turn's reading said what the player did about a source (`ask`, `answer` or `none`). The engine's text resolvers for THIS message (the `move:<id>` call) are handed it, so they read
    no words for a source. A message with no reading leaves nothing here and the engine reads the words as before."""
    key = user or ""
    if client_msg_id and isinstance(source, dict):
        _SOURCE_READ[key] = (str(client_msg_id), source)
    else:
        _SOURCE_READ.pop(key, None)


def _source_for(user: str | None, idempotency_key: str | None) -> dict | None:
    got = _SOURCE_READ.get(user or "")
    if got and idempotency_key and idempotency_key == f"move:{got[0]}":
        return got[1]
    return None


async def resolve_player_move(text: str, idempotency_key: str | None = None, user: str | None = None, previous_reply: str | None = None, skip: list | None = None, max_legs: int | None = None, bed: dict | None = None, source: dict | None = None, search_id: str | None = None) -> dict:
    """ORW-419 (intent-first moves): ask the engine to resolve the PLAYER'S OWN move from their message text, BEFORE the
    narrator runs. The engine parses the words, moves the player through the same code as ``moveTo`` (a comp/ceremony pin
    refuses it in fiction) and records the Vault-free ``playerMove`` ``{from, to}`` / ``{refused, reason}`` on the turn
    state. Returns ``{playerMove, whereabouts, beatSeq}``; ``playerMove`` is null when the words held no clear move (the
    post-reply move belt stays the fallback). The key is sent only when given, so a retry re-drive de-dups."""
    args: dict = {"text": str(text)}
    if previous_reply:
        args["previousReply"] = str(previous_reply)[-6000:]  # ORW-1003: for "head over there" / "I follow her"
    if idempotency_key:
        args["idempotencyKey"] = str(idempotency_key)
    if skip:  # ORW-1014: the act-first round already decided this message's move and/or bed claim; the other resolvers in the seam still run
        args["skip"] = [str(x) for x in skip if x in ("move", "bed")]
    if bed:  # ORW-1659: the turn's reading made this bed claim (a bedroom id, a single/double when said): the engine reads no bed intent from the words when it is present
        args["bed"] = ({"kind": bed["ask"], "who": str(bed.get("who"))} if bed.get("ask") in ("swap", "near") else  # ORW-1666: a swap ask or a bed near a houseguest, by id
                       {"kind": "claim", "room": str(bed.get("room")), **({"prefer": bed["prefer"]} if bed.get("prefer") in ("single", "double") else {})})
    source = source if source is not None else _source_for(user, idempotency_key)
    if isinstance(source, dict) and source.get("kind") in ("ask", "answer", "none"):  # ORW-1678: what the reading made of the player's words about a source; the engine reads no words for it when present
        args["source"] = ({"kind": "ask", "who": [str(x) for x in (source.get("who") or [])]} if source["kind"] == "ask" else
                          {"kind": "answer", "named": [str(x) for x in (source.get("named") or [])], **({"declined": True} if source.get("declined") else {})} if source["kind"] == "answer" else {"kind": "none"})
    meeting = _meeting_for(user, idempotency_key)
    if meeting is not None:  # ORW-1300: the reading's typed meeting call; the engine reads none from the words
        args["meeting"] = dict(meeting)
    if search_id:  # ORW-1300: the turn's reading says who the player is looking for (a houseguest id): the engine reads no search from the words
        args["search"] = {"who": str(search_id)}
    if max_legs is not None:  # ORW-1135: the act-first caller caps the legs of the search it commits (and takes the 'right here' result for a target already in the room)
        args["maxLegs"] = int(max_legs)
    logger.info("[orwell] resolvePlayerMove move-source=%s", "reading" if (search_id or "move" in (skip or [])) else "words")  # ORW-1300: which side decided this message's move (no content)
    return await _call("resolvePlayerMove", args, user=user)
