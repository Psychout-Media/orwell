# src/middleware.py
# Shared middleware, decorators, and request helpers

import os
import re
import secrets

from fastapi import HTTPException, Request
from starlette.responses import Response




def is_cors_preflight(method: str, headers) -> bool:
    """True for a genuine CORS preflight: an OPTIONS request carrying the
    Access-Control-Request-Method header. Such requests are credential-less by
    design and must reach CORSMiddleware to be answered -- gating them on auth
    401s the preflight and breaks every cross-origin browser/WebView client.
    Pure so it can be unit-tested without standing up the app."""
    return method == "OPTIONS" and "access-control-request-method" in headers


# Headers that prove a request was forwarded by a proxy/tunnel (cloudflared, nginx, Caddy,
# Tailscale Funnel, …). cloudflared connects to the app FROM 127.0.0.1, so without this check
# every tunneled request would look like loopback and could bypass auth. Shared by app.py's
# AuthMiddleware and any route (e.g. the first-run setup race, SEC-1) that needs the same
# direct-loopback-only guarantee.
PROXY_FWD_HEADERS = (
    "cf-connecting-ip", "cf-ray", "cf-visitor",
    "x-forwarded-for", "x-forwarded-host", "x-real-ip", "forwarded",
)


def is_trusted_loopback(request: Request) -> bool:
    """True ONLY for a DIRECT loopback connection with no proxy/tunnel forwarding headers.

    A bare ``client.host in ('127.0.0.1', '::1')`` check is unsafe behind a Cloudflare tunnel /
    reverse proxy: those connect from loopback, so a remote visitor would otherwise inherit
    local trust. Orwell's own in-process loopback calls carry none of these headers, so they
    still qualify. Pure (no app/db import) so it unit-tests without standing up the app."""
    client = getattr(request, "client", None)
    host = client.host if client else None
    if host not in ("127.0.0.1", "::1"):
        return False
    for _h in PROXY_FWD_HEADERS:
        if request.headers.get(_h):
            return False
    return True


def has_in_process_mark(request: Request) -> bool:
    """ORW-179: True for ANY tool-layer call made IN PROCESS (core.internal_call), whoever it acts for. A
    network request cannot imitate it (no token, no header opens it); always False in the game build. The
    strict doors (the Vault unseal, root operations) use this to REFUSE every in-process call."""
    from core.internal_call import in_process_caller
    return in_process_caller(request) is not None


def is_internal_tool_request(request: Request) -> bool:
    """The trust rule (ORW-179 + ORW-1613): an in-process tool call counts as admin-equivalent ONLY when it
    acts for no account, or for an account that is an admin. A tool working for a non-admin (or an unknown
    account) gets that account's own rights, nothing more. Always False in the game build. Every route that
    trusts the tool layer asks this, never the ``"internal-tool"`` identity label."""
    from core.internal_call import in_process_caller
    caller = in_process_caller(request)
    if caller is None:
        return False
    if caller.owner is None:
        return True
    try:
        auth_mgr = getattr(request.app.state, "auth_manager", None)
        return bool(auth_mgr is not None and getattr(auth_mgr, "is_configured", False) and auth_mgr.is_admin(caller.owner))
    except Exception:  # cannot tell: not trusted
        return False


def auth_disabled() -> bool:
    """True when ``AUTH_ENABLED`` is switched off, read live from the environment each call. The EXACT rule `require_admin` and `require_entitlement` use
    (`.lower()` with no `.strip()`: a value like "false\n" or " false" does NOT switch auth off). Every place that treats auth as off calls this, so two readers can
    never disagree about whether it is on (ORW-1615)."""
    return os.getenv("AUTH_ENABLED", "true").lower() == "false"


def require_admin(request: Request):
    """Raise 403 if the current user isn't an admin.
    Allows access when auth is explicitly disabled, or for the tool layer's in-process call
    (core.internal_call; never in the game build, never from the network).
    """
    if is_internal_tool_request(request):
        return

    auth_mgr = getattr(request.app.state, "auth_manager", None)
    if auth_disabled():
        return
    if not auth_mgr or not auth_mgr.is_configured:
        raise HTTPException(403, "Admin only")
    user = getattr(request.state, "current_user", None)
    if not user or not auth_mgr.is_admin(user):
        raise HTTPException(403, "Admin only")


def require_vault_reveal(request: Request):
    """SEC-4 — the STRICT gate for the ONE sanctioned Vault-unseal path (mandate #2's
    ``producerVault`` DEBUG override): the ``/api/admin/ops/producer-vault`` unseal and the
    ``/api/admin/debug-bundle?vault=1`` opt-in.

    Unlike :func:`require_admin`, this does NOT honor the blanket ``AUTH_ENABLED=false`` bypass.
    The Vault Wall (mandate #2) walls secret state from the player AND the admin/God-Mode human;
    the sole debug reveal must be an *authenticated admin channel*, never the auth-off free-for-all
    (on a network-exposed, auth-disabled box that bypass let ANY unauthenticated caller dump the
    live Vault with a single URL — a direct Vault Wall violation). So: regardless of AUTH_ENABLED,
    a genuine admin session is required; anything else is 403. ORW-179: the tool layer's in-process
    call is NOT honoured here either: no agent tool may unseal the Vault.

    On an auth-off single-player build there is no admin identity, so the web reveal is simply
    unavailable — the correct posture (spoilers ruin the game above all else). Operator debugging
    still has an admin session and the engine's own separate admin token."""
    # NOTE: deliberately NO ``AUTH_ENABLED=false`` short-circuit here.
    if has_in_process_mark(request):  # ORW-179: any in-process call, even one acting for an admin account
        raise HTTPException(403, "Vault unseal requires an authenticated admin")
    auth_mgr = getattr(request.app.state, "auth_manager", None)
    if not auth_mgr or not auth_mgr.is_configured:
        raise HTTPException(403, "Vault unseal requires an authenticated admin")
    user = getattr(request.state, "current_user", None)
    if not user or not auth_mgr.is_admin(user):
        raise HTTPException(403, "Vault unseal requires an authenticated admin")


def require_entitlement(request: Request, entitlement: str):
    """Raise 403 unless the current user holds the named entitlement (feature 0029).

    The server-side gate for app-admin powers (manage_users, manage_llm_settings):
    UI hiding is never trusted. Honors the same in-process / AUTH_ENABLED bypasses as
    `require_admin`. Today every entitlement is admin-carried, so this is a stricter,
    intent-named superset of `require_admin` that finer grants can later relax.
    """
    if is_internal_tool_request(request):
        return

    if auth_disabled():
        return
    auth_mgr = getattr(request.app.state, "auth_manager", None)
    if not auth_mgr or not auth_mgr.is_configured:
        raise HTTPException(403, "Not permitted")
    user = getattr(request.state, "current_user", None)
    if not user or not auth_mgr.has_entitlement(user, entitlement):
        raise HTTPException(403, "Not permitted")


class PureDispatchMiddleware:
    """ORW-175: a pure-ASGI home for a `dispatch(request, call_next)` that only DECIDES (answers itself, or passes the request on) and never
    touches the downstream response. BaseHTTPMiddleware ran every request through a task and a memory stream (overhead on every request,
    and cancel quirks on streamed replies); here a passed-on request goes straight to the app. `call_next` returns a marker, so a dispatch
    written for BaseHTTPMiddleware (`return await call_next(request)`) works unchanged. Non-HTTP scopes (WebSocket, lifespan) pass
    through untouched, as BaseHTTPMiddleware passed them."""

    _PASS = object()

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope, receive)

        async def call_next(_req):
            return self._PASS

        result = await self.dispatch(request, call_next)
        if result is self._PASS:
            await self.app(scope, receive, send)
        else:
            await result(scope, receive, send)

    async def dispatch(self, request, call_next):  # pragma: no cover - subclasses define it
        return await call_next(request)


class SecurityHeadersMiddleware:
    """Add standard security headers to all responses. ORW-175: pure ASGI (it was a BaseHTTPMiddleware): the nonce is set on the request
    state before the app runs, and the headers are set on the response's start message, so a streamed body passes through unbuffered."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        # Generate a per-request nonce for inline scripts
        nonce = secrets.token_hex(16)
        request = Request(scope)
        request.state.csp_nonce = nonce

        async def send_with_headers(message):
            if message.get("type") == "http.response.start":
                response = _HeaderView(message)
                self._apply(request, response, nonce)
            await send(message)

        await self.app(scope, receive, send_with_headers)

    @staticmethod
    def _apply(request, response, nonce) -> None:
        path = request.url.path

        # Tool render endpoints are served inside iframes — allow framing by self
        is_tool_render = path.startswith("/api/tools/") and path.endswith("/render")
        # PDF previews are embedded by the in-app document library. Keep the
        # exception route-scoped so normal app pages remain unframeable.
        is_document_pdf_preview = path.startswith("/api/document/") and path.endswith("/render-pdf")
        # Visual report pages are self-contained HTML — need inline scripts + external images
        is_report = path.startswith("/api/research/report/")

        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        # SEC-4: the game build has no mic feature — deny the capability entirely so a same-origin
        # XSS / compromised inherited module can't `getUserMedia({audio})`. The full inherited
        # workspace (ORWELL_GAME_BUILD=0) keeps microphone=(self) for its voice features.
        try:
            from src.settings import game_build_enabled
            _mic = "()" if game_build_enabled() else "(self)"
        except Exception:
            _mic = "(self)"
        response.headers["Permissions-Policy"] = f"camera=(), microphone={_mic}, geolocation=()"

        is_https = (
            request.url.scheme == "https"
            or request.headers.get("X-Forwarded-Proto") == "https"
        )
        if is_https:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

        if is_report:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; "
                "script-src 'self' 'unsafe-inline'; "
                "style-src 'self' 'unsafe-inline'; "
                "font-src 'self'; "
                "img-src 'self' data: blob: https:; "
                "connect-src 'self'; "
                "frame-ancestors 'none'"
            )
        elif is_tool_render:
            # Tool iframe content: skip all framing headers — the iframe's
            # sandbox="allow-scripts" attribute provides isolation.
            # Don't overwrite the route's own restrictive CSP either.
            pass
        elif is_document_pdf_preview:
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; "
                "frame-ancestors 'self'"
            )
        else:
            response.headers["X-Frame-Options"] = "DENY"
            # NOTE: `style-src 'unsafe-inline'` is intentionally retained.
            # `static/index.html` and `static/login.html` ship inline <style>
            # blocks, and several JS modules build runtime `style=""` attrs.
            # Migrating to nonce-only requires templating the HTML files +
            # auditing every JS-set style attribute. Since inline styles
            # don't execute script, the residual risk is visual-only.
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; "
                f"script-src 'self' 'nonce-{nonce}' https://cdn.jsdelivr.net; "
                # fonts.googleapis.com serves the opt-in Google-font stylesheet the
                # theme picker injects (a <link rel=stylesheet>); fonts.gstatic.com
                # serves the actual .woff2 files it references. Both are required or a
                # selected `gf:` font is blocked at runtime and silently falls back to
                # the offline built-ins. The four built-in fonts stay fully offline
                # ('self'); the Google option is an explicit, privacy-disclosed opt-in.
                "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
                "font-src 'self' https://cdn.jsdelivr.net https://fonts.gstatic.com; "
                "img-src 'self' data: blob:; "
                "media-src 'self' blob:; "
                "connect-src 'self'; "
                "frame-src 'self'; "
                "frame-ancestors 'none'"
            )


class _HeaderView:
    """`.headers` over an ASGI response-start message, so the header rules read as they did on a Response (assignment replaces)."""

    def __init__(self, message):
        from starlette.datastructures import MutableHeaders
        message["headers"] = list(message.get("headers") or [])  # edited in place: a list, whatever the app sent
        self.headers = MutableHeaders(scope=message)


# ========= PUBLIC-DEPLOYMENT PERIMETER (feature 0067 / ADR 0007) =========
# Self-contained config helpers (no app/db imports) so they unit-test in isolation —
# matching `is_cors_preflight` above, which is "pure so it can be unit-tested without
# standing up the app."

def _env_truthy(value) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


# Control characters: C0 (incl. \n \r \t and NUL), DEL, C1, and the Unicode line/paragraph
# separators. None of them belongs in a value the admin routes persist into a side-file that a ROOT
# ops script later reads and writes into data/.env — a newline would start a new KEY=VALUE line.
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


def has_control_chars(value) -> bool:
    """True iff ``value`` (a string, or a list/tuple of them) contains a control character."""
    if isinstance(value, (list, tuple)):
        return any(has_control_chars(v) for v in value)
    if value is None:
        return False
    return bool(_CONTROL_CHARS_RE.search(str(value)))


def control_char_fields(**fields) -> list:
    """The names of the given fields whose value contains a control character (newline included).
    Admin routes call this BEFORE writing anything and answer 400 naming the fields."""
    return [name for name, value in fields.items() if has_control_chars(value)]


def allowed_hosts_from_env(env=None) -> list:
    """The Host-header allow-list for Starlette's TrustedHostMiddleware.

    Reads ALLOWED_HOSTS (comma-separated). Defaults to ["*"] (accept any Host) so
    dev / trusted-LAN deployments are byte-identical to before. A public deployment
    MUST set ALLOWED_HOSTS to its domain(s) — e.g. "your-domain.example,www.your-domain.example" —
    so Host-header attacks are rejected (feature 0067 / ADR 0007).
    """
    env = os.environ if env is None else env
    raw = (env.get("ALLOWED_HOSTS") or "").strip()
    if not raw:
        return ["*"]
    hosts = []
    for h in (x.strip() for x in raw.split(",")):
        if not h:
            continue
        # ORW-465: Starlette strips the port from the request Host BEFORE comparing, so an entry written with a port ("game.example.com:8443") matches no Host and every request is
        # refused (400). The port is not part of the host name: drop it ([v6]:port keeps its brackets).
        m = re.match(r"^(\[[0-9A-Fa-f:.]+\]|[^:\s]+):\d{1,5}$", h)
        hosts.append(m.group(1) if m else h)
    return hosts or ["*"]


def assert_public_profile_safe(env=None) -> None:
    """Fail closed for an internet-facing deployment (feature 0067 / ADR 0007).

    When the public profile is selected (ORWELL_PUBLIC truthy) this raises
    RuntimeError — NAMING every offending setting — rather than letting the app
    boot and silently serve the game in the clear or with authentication off. It is
    a no-op when ORWELL_PUBLIC is unset, so the default / single-tenant start path
    is unchanged. app.py calls it at module load, so an unsafe public posture means
    the process exits non-zero instead of starting.

    Unsafe ⇔ any of:
      - AUTH_ENABLED=false        authentication disabled (require_admin short-circuits)
      - LOCALHOST_BYPASS=true     loopback auth bypass enabled
      - SECURE_COOKIES != true    session cookies would not be marked Secure over HTTPS
      - ALLOWED_HOSTS unset/"*"   the Host header is not pinned to your domain
      - ALLOWED_ORIGINS unset/"*"/non-https
                                  CORS runs allow_credentials=True, so a "*" or http
                                  origin would reflect credentials to an arbitrary site
      - ORWELL_BIND_HOST non-loopback
                                  the app binds a public/wildcard interface directly,
                                  bypassing the reverse-proxy/tunnel perimeter
    """
    env = os.environ if env is None else env
    if not _env_truthy(env.get("ORWELL_PUBLIC")):
        return
    problems = []
    # A control character (a newline above all) in any value that gets written into data/.env would
    # start a new KEY=VALUE line there — fail closed, naming the key, before anything is persisted.
    for _key in ("ALLOWED_HOSTS", "ALLOWED_ORIGINS", "ORWELL_BIND_HOST"):
        # Check the RAW value (no .strip(): that would hide a leading newline such as "\nAUTH_ENABLED=false").
        # Only a trailing line ending is tolerated (a CRLF-edited .env); it cannot start a new line.
        if has_control_chars((env.get(_key) or "").rstrip("\r\n")):
            problems.append(f"{_key} contains a control character (e.g. a newline)")
    if (env.get("AUTH_ENABLED", "true") or "").strip().lower() == "false":
        problems.append("AUTH_ENABLED=false (authentication disabled)")
    if _env_truthy(env.get("LOCALHOST_BYPASS")):
        problems.append("LOCALHOST_BYPASS=true (loopback auth bypass enabled)")
    if (env.get("SECURE_COOKIES", "false") or "").strip().lower() != "true":
        problems.append("SECURE_COOKIES is not 'true' (session cookies would not be marked Secure)")
    if allowed_hosts_from_env(env) == ["*"]:
        problems.append("ALLOWED_HOSTS is unset (the Host header is not pinned to your domain)")
    # SEC-1: the app mounts CORSMiddleware with allow_credentials=True. Starlette then reflects
    # the request Origin (and emits Access-Control-Allow-Credentials: true) for a "*" allow-list,
    # so a wildcard or plaintext-http origin on a public deployment lets any site issue
    # credentialed cross-origin reads. Require an explicit https origin allow-list, mirroring the
    # ALLOWED_HOSTS pin above. (Unset is treated as unsafe here — the operator must name origins,
    # not inherit the dev localhost default — same posture as ALLOWED_HOSTS.)
    origins = [o.strip() for o in (env.get("ALLOWED_ORIGINS", "") or "").split(",") if o.strip()]
    if (not origins) or ("*" in origins) or any(not o.startswith("https://") for o in origins):
        problems.append(
            "ALLOWED_ORIGINS is unset/'*'/non-https (credentialed CORS would reflect arbitrary or "
            "insecure origins — set it to your https domain(s))"
        )
    # EXPOSE-1: a public deployment must sit BEHIND the cloudflared/Caddy perimeter, bound to
    # loopback — never directly on a public/wildcard interface. ORWELL_BIND_HOST defaults to
    # 127.0.0.1 (loopback, the value the status route reports); if an operator points it at
    # 0.0.0.0 or a routable address the app is served in the clear, bypassing the proxy/TLS.
    bind_host = (env.get("ORWELL_BIND_HOST") or "127.0.0.1").strip()
    if bind_host.lower() not in ("127.0.0.1", "::1", "localhost"):
        problems.append(
            f"ORWELL_BIND_HOST={bind_host} (binds a public/non-loopback interface, bypassing the "
            "reverse-proxy/tunnel perimeter — bind 127.0.0.1 and front it with cloudflared/Caddy)"
        )
    if problems:
        raise RuntimeError(
            "Refusing to start an ORWELL_PUBLIC (internet-facing) deployment with an unsafe "
            "security posture:\n  - " + "\n  - ".join(problems) + "\n"
            "Fix these in data/.env (AUTH_ENABLED=true, LOCALHOST_BYPASS=false, SECURE_COOKIES=true, "
            "ALLOWED_HOSTS=<your-domain>, ALLOWED_ORIGINS=https://<your-domain>, "
            "ORWELL_BIND_HOST=127.0.0.1) — or unset "
            "ORWELL_PUBLIC for a trusted-LAN deployment. "
            "See docs/INSTALL.md -> Public deployment."
        )


def assert_auth_off_requires_loopback(env=None) -> None:
    """SEC-3 — fail closed when authentication is off AND the process is reachable beyond loopback.

    When ``AUTH_ENABLED=false`` the operator has explicitly turned off authentication (a reasonable
    choice for a genuinely single-operator, loopback-only install) — but ``tool_security``'s
    ``owner_is_admin_or_single_user`` fail-open ALSO grants every caller admin-equivalent tool access
    while unconfigured, including ``bash``/``python`` (arbitrary code execution). That is only safe
    while the process is unreachable beyond loopback. ``assert_public_profile_safe`` only fires when
    ``ORWELL_PUBLIC`` is explicitly set, so it does NOT catch "AUTH_ENABLED=false and reachable but the
    operator never set ORWELL_PUBLIC" — a forgotten port-forward, a LAN believed private, or a
    Tailscale/VPN misconfiguration.

    This raises RuntimeError — naming the offending setting — whenever ``AUTH_ENABLED=false`` AND
    ``ORWELL_BIND_HOST`` names a non-loopback interface, regardless of ``ORWELL_PUBLIC``. It is a
    no-op (byte-identical startup) for every other posture: ``AUTH_ENABLED=true`` (the default), or
    ``AUTH_ENABLED=false`` with the default loopback bind. app.py calls it unconditionally at module
    load, alongside ``assert_public_profile_safe``, so an unsafe auth-off-and-reachable posture means
    the process exits non-zero instead of granting silent unauthenticated shell access.
    """
    env = os.environ if env is None else env
    if (env.get("AUTH_ENABLED", "true") or "").strip().lower() != "false":
        return
    bind_host = (env.get("ORWELL_BIND_HOST") or "127.0.0.1").strip()
    if bind_host.lower() in ("127.0.0.1", "::1", "localhost"):
        return
    raise RuntimeError(
        "Refusing to start with AUTH_ENABLED=false and a non-loopback ORWELL_BIND_HOST "
        f"({bind_host}). With authentication disabled, every network caller gets full tool access "
        "(including bash/python — see tool_security.owner_is_admin_or_single_user's unconfigured-mode "
        "fail-open), so a reachable bind is unauthenticated remote code execution. Fix: set "
        "AUTH_ENABLED=true, or bind to loopback (ORWELL_BIND_HOST=127.0.0.1) and put a reverse "
        "proxy/tunnel with its own authentication in front. See docs/INSTALL.md -> Public deployment."
    )


# ========= LOCAL HTTPS (feature 0074 / ADR 0014) =========
# Pure, self-contained helpers (no app/db imports) for the local TLS terminator — matching the
# perimeter helpers above. The ORWELL_TLS_* variables are the tunable "backend variables" managed by
# the control panel + the admin "Local HTTPS" card; these parse + sanitise them so the route and its
# tests share one definition. Host names become Caddyfile DATA (never a command), but we still reject
# anything that isn't a plausible hostname/IP — defense in depth against a typo or an injected
# directive.

# A single hostname (optional leading "*." wildcard) or a dotted IPv4 — letters/digits/dot/hyphen,
# bounded by an alphanumeric on each end. Deliberately rejects whitespace, slashes, braces, and
# semicolons (the Caddyfile-injection-relevant characters). Anchored with \Z, not $: `$` also matches
# just BEFORE a trailing newline, which would let "name\n" through.
_TLS_NAME_RE = re.compile(r"^(\*\.)?[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?\Z")

# The local hostnames covered when ORWELL_TLS_LOCAL_NAMES is unset.
DEFAULT_LOCAL_TLS_NAMES = ["orwell.lan", "orwell.local"]


def sanitize_tls_names(names) -> list:
    """Filter a comma-string or list of host names to the valid ones (strict allow-list).

    Returns a de-duplicated list preserving first-seen order. Anything that is not a plausible
    hostname/IP (per ``_TLS_NAME_RE``) is dropped — the apply layer must never write an unvetted
    string into the generated Caddyfile."""
    if isinstance(names, str):
        items = names.split(",")
    elif isinstance(names, (list, tuple)):
        items = []
        for n in names:
            items.extend(str(n).split(","))
    else:
        return []
    out: list = []
    seen: set = set()
    for raw in items:
        tok = str(raw).strip()
        if not tok or tok in seen:
            continue
        if _TLS_NAME_RE.match(tok):
            out.append(tok)
            seen.add(tok)
    return out


def local_tls_names_from_env(env=None) -> list:
    """The local hostnames the terminator covers (``ORWELL_TLS_LOCAL_NAMES``), default
    ``orwell.lan,orwell.local``. Always sanitised."""
    env = os.environ if env is None else env
    raw = (env.get("ORWELL_TLS_LOCAL_NAMES") or "").strip()
    if not raw:
        return list(DEFAULT_LOCAL_TLS_NAMES)
    return sanitize_tls_names(raw) or list(DEFAULT_LOCAL_TLS_NAMES)


def tls_mode_from_env(env=None) -> str:
    """The local TLS mode (``ORWELL_TLS_MODE``): ``off`` (default) or ``local``. Anything else
    normalises to ``off`` so an unknown value never silently arms the terminator."""
    env = os.environ if env is None else env
    mode = (env.get("ORWELL_TLS_MODE") or "off").strip().lower()
    return mode if mode in ("off", "local") else "off"


# ORW-1050: per-request timing + unhandled-500 traceback.
# uvicorn's access line carries no duration and a route that raised left no cause in the
# journal. Pure ASGI (not BaseHTTPMiddleware) so streaming responses are not buffered.
# Logs ONLY method, path (no query string), status and elapsed ms: no bodies, headers,
# tokens or user identifiers.
import logging as _logging
import time as _time

_access_log = _logging.getLogger("orwell.access")
SLOW_REQUEST_SECONDS = 2.0

# ORW-1438: a request id on every access line (and on the response as `x-request-id`), so a slow or failed request can be matched across log lines. A caller's own `x-request-id` is kept when it is a
# short plain token (a proxy's id then runs through); anything else is replaced by a fresh random one. The id names a request, never a person: it carries no user, token or content.
import contextvars as _contextvars
import re as _re
import uuid as _uuid

_request_id_var = _contextvars.ContextVar("orwell_request_id", default="")
_REQUEST_ID_OK = _re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def current_request_id() -> str:
    """The id of the request being served in this task (empty outside a request): other log lines may add it."""
    return _request_id_var.get()


def _request_id_from(scope) -> str:
    for k, v in scope.get("headers") or []:
        if k == b"x-request-id":
            cand = v.decode("latin-1", "replace")
            if _REQUEST_ID_OK.match(cand):
                return cand
            break
    return _uuid.uuid4().hex[:16]


class AccessTimingMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        start = _time.perf_counter()
        status = {"code": 0}
        rid = _request_id_from(scope)
        token = _request_id_var.set(rid)

        async def _send(message):
            if message.get("type") == "http.response.start":
                status["code"] = message.get("status", 0)
                message = {**message, "headers": [*(message.get("headers") or []), (b"x-request-id", rid.encode("latin-1"))]}
            await send(message)

        method = scope.get("method", "")
        path = scope.get("path", "")
        try:
            await self.app(scope, receive, _send)
        except Exception:
            ms = (_time.perf_counter() - start) * 1000.0
            _access_log.error(
                "%s %s -> 500 unhandled exception in %.0f ms rid=%s", method, path, ms, rid, exc_info=True
            )
            raise
        finally:
            _request_id_var.reset(token)
        ms = (_time.perf_counter() - start) * 1000.0
        level = _logging.WARNING if ms >= SLOW_REQUEST_SECONDS * 1000 else _logging.INFO
        _access_log.log(level, "%s %s -> %s in %.0f ms rid=%s", method, path, status["code"], ms, rid)
