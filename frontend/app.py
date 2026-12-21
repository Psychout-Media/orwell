# app.py — slim orchestrator
import re
import mimetypes
import os


def register_static_mime_types() -> None:
    """Force stable JS module MIME types across platforms.

    Some native Windows setups inherit stale/incorrect registry mappings for
    ``.js``/``.mjs``, which can make Starlette serve ES modules with a non-JS
    ``Content-Type`` and cause the UI to load but fail on click. Re-register the
    standard MIME types at startup so static assets are served consistently.
    """

    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("application/javascript", ".mjs")


register_static_mime_types()

# Windows: force HuggingFace/fastembed to COPY model files instead of symlinking.
# On a network-share/UNC data dir Windows can't follow HF's symlinks ([WinError
# 1463]), so the ONNX embedding model fails to load. huggingface_hub reads this
# at import time, so set it before anything pulls it in. (Mirrored in
# src/embeddings.py for non-server entrypoints.)
if os.name == "nt":
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS", "1")
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

from dotenv import load_dotenv
# encoding="utf-8-sig" tolerates a UTF-8 BOM in .env — a common Windows gotcha
# when the file is saved from Notepad. Without this, the first key parses as
# "﻿AUTH_ENABLED" instead of "AUTH_ENABLED", so AUTH_ENABLED=false (etc.)
# is silently ignored and the user is unexpectedly forced to log in (issue #142).
# utf-8-sig reads plain UTF-8 (no BOM) identically, so this is safe everywhere.
load_dotenv(encoding="utf-8-sig")

import asyncio
import logging
from datetime import datetime
from typing import Dict

from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse, FileResponse, HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

# Core imports
from core.constants import (
    BASE_DIR, STATIC_DIR, SESSIONS_FILE,
    REQUEST_TIMEOUT, OPENAI_API_KEY,
)
from core.database import SessionLocal, ApiToken
from core.middleware import SecurityHeadersMiddleware, is_cors_preflight
from core.auth import AuthManager
from core.exceptions import (
    SessionNotFoundError, InvalidFileUploadError,
    LLMServiceError, WebSearchError,
)

import bcrypt as _bcrypt

from src.app_helpers import abs_join
from src.generated_images import GENERATED_IMAGE_HEADERS, resolve_generated_image_path
from starlette.responses import RedirectResponse

# ========= LOGGING =========
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
)
logger = logging.getLogger(__name__)

# L37 — quiet the per-request httpx access lines ("INFO HTTP Request: GET …/models 200").
# The FE warms/keepalives the LLM endpoints' /models every ~60s and model discovery polls them
# too, so httpx's INFO log of every request firehosed the journal (and the ops-panel.log tail
# that captures it). Request-level access logs from the HTTP client are noise; raise httpx (and its
# transport, httpcore) to WARNING so real client errors still surface but the steady drip is gone.
from src.log_quiet import quiet_http_loggers as _quiet_http_loggers
_quiet_http_loggers()

# 0071 — secret redaction on every log record: vendor-prefixed API keys, auth header values,
# and URL query-param secrets are masked before they reach any log sink. Wire before any
# logger emits so nothing slips through the startup lines.
from src.secret_redaction import install_log_redaction as _install_log_redaction
_install_log_redaction()

# ========= APP =========
def _release_version() -> str:
    from src.orwell_version import get_version
    return get_version()


# Lifespan is defined below (after all helpers it references are in scope)
# and passed to FastAPI so we can use the modern context-manager lifecycle
# instead of the deprecated @app.on_event("startup"/"shutdown") decorators.
app = FastAPI(
    title="AI Chat Application",
    description="Comprehensive AI chat with memory, research, and multi-modal capabilities",
    version=_release_version(),   # the one release version (src/orwell_version.py), same as /api/version
)

# ORW-179: the tool layer reaches this app's own routes IN PROCESS (core.internal_call), never over HTTP.
from core.internal_call import bind_app as _bind_in_process_app
_bind_in_process_app(app)

# ========= CORS =========
allowed_origins = os.getenv("ALLOWED_ORIGINS", "http://localhost,http://127.0.0.1").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=[
        "Accept",
        "Authorization",
        "Content-Type",
        "X-API-Key",
        "X-Auth-Token",
        # ORW-179 / SEC-18: no internal credential header is advertised to a cross-origin page. The loopback token and
        # owner headers are gone: the tool layer calls the app in process (core.internal_call).
        "X-Requested-With",
        "X-TZ-Offset",
    ],
)

# ========= TRUSTED HOST (Host-header pin) =========
# Pins the Host header to ALLOWED_HOSTS (feature 0067 / ADR 0007). Defaults to ["*"]
# (accept any Host) so dev / trusted-LAN deployments are unaffected; a public deploy sets
# ALLOWED_HOSTS=<your-domain> (comma-separate several) to reject Host-header attacks. The
# public-profile boot guard below refuses to start if this is left unset under ORWELL_PUBLIC.
from starlette.middleware.trustedhost import TrustedHostMiddleware
from core.middleware import allowed_hosts_from_env
app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts_from_env(os.environ))

# ========= SECURITY HEADERS MIDDLEWARE =========
app.add_middleware(SecurityHeadersMiddleware)


# ========= REQUEST LIMIT (ORW-1472: never an error for work that finished) =========
# After REQUEST_HARD_TIMEOUT seconds with no answer started, the request is answered 202 + X-Orwell-Pending
# and the handler KEEPS RUNNING (the old limit only stopped waiting: the handler ran on and its real answer
# was replaced by a 504). The finished answer is held and
# GET /api/request-result/<token> hands it over; static/js/orwellPendingResult.js polls it for the page.
# A handler still running at REQUEST_HANDLER_CEILING is stopped and recorded (record_soft_failure), and the
# poll says so. A repeat carrying X-Orwell-Request-Id never runs the handler twice. See src/request_limit.py.
# Whitelisted paths (streaming, long-running shell exec, research) are exempt because they legitimately stay open.
import asyncio as _asyncio
from src.request_limit import RequestLimitMiddleware as _RequestLimitMiddleware

REQUEST_HARD_TIMEOUT = float(os.getenv("REQUEST_HARD_TIMEOUT", "45"))
REQUEST_HANDLER_CEILING = float(os.getenv("REQUEST_HANDLER_CEILING", "600"))
_TIMEOUT_EXEMPT_PREFIXES = (
    "/api/chat",            # streaming
    "/api/shell/stream",    # SSE
    "/api/research",        # multi-minute jobs
    "/api/model/download",  # tmux setup may run pip installs
    "/api/model/probe",     # SSE; iterates models with up to 8s timeout each
    "/api/model-endpoints", # /probe sub-route also iterates models
    "/api/cookbook/setup",  # remote pacman/apt installs
    "/api/upload",          # large files
    "/api/image",           # diffusion proxies (inpaint/harmonize/upscale/etc.) — own 120s httpx timeout
    # 2026-07-17 — the casting-open cast pre-warm runs genesis + identity INLINE (minutes on a
    # live model) before backgrounding deep authoring. wait_for CANCELS the handler on timeout,
    # so the 45s cap didn't just 504 the fetch — it ABORTED genesis mid-flight and threw the
    # enrichment away, forcing create-time to redo it inline (the multi-minute finalize spinner
    # the 2026-07-16 playtest audit flagged). The route is fail-open and fire-and-forget from
    # the browser; letting it run to completion is the whole point.
    "/api/orwell/prewarm-cast",
)
# Routes whose repeat after a FAILED run (a hang stopped at the ceiling) is safe by their own code, so the page retries them:
# the decision carries the card's idempotency key (the engine replays a duplicate verbatim), the cast-photo and conclude-season
# calls are idempotent by design, and the studio generate buys nothing for a repeated request id (ORW-1455/1463).
_RETRY_SAFE_AFTER_FAILURE = (
    "/api/orwell/decision",
    "/api/orwell/casting/photo",
    "/api/orwell/conclude-season",
    "/api/orwell/portrait/studio/generate",
)
app.add_middleware(_RequestLimitMiddleware, limit=REQUEST_HARD_TIMEOUT, ceiling=REQUEST_HANDLER_CEILING,
                   exempt_prefixes=_TIMEOUT_EXEMPT_PREFIXES, retry_safe_paths=_RETRY_SAFE_AFTER_FAILURE)

# ========= AUTH =========
from routes.auth_routes import setup_auth_routes, SESSION_COOKIE

auth_manager = AuthManager()
app.state.auth_manager = auth_manager
from src.auth_helpers import bind_live_auth_manager as _bind_live_auth_manager
_bind_live_auth_manager(auth_manager)  # ORW-1627: request-free callers read this one, never a second copy
AUTH_ENABLED = os.getenv("AUTH_ENABLED", "true").lower() != "false"
LOCALHOST_BYPASS = os.getenv("LOCALHOST_BYPASS", "false").lower() == "true"
if LOCALHOST_BYPASS:
    logger.warning("LOCALHOST_BYPASS is enabled, loopback requests bypass authentication. Do not expose this instance to a network.")

# Public-profile fail-closed guard (feature 0067 / ADR 0007): if ORWELL_PUBLIC is set
# (an internet-facing deployment), refuse to boot with an unsafe security posture — auth
# off, localhost-bypass on, insecure cookies, or an unpinned Host header — instead of
# silently serving the game in the clear. No-op when ORWELL_PUBLIC is unset, so the
# default / trusted-LAN start path is byte-identical.
from core.middleware import assert_public_profile_safe, assert_auth_off_requires_loopback
assert_public_profile_safe(os.environ)
# SEC-3: independent of ORWELL_PUBLIC — refuse to boot with AUTH_ENABLED=false on a
# non-loopback bind (every network caller would get unauthenticated bash/python tool
# access via tool_security's unconfigured-mode fail-open). See middleware.py's docstring.
assert_auth_off_requires_loopback(os.environ)

if AUTH_ENABLED:
    AUTH_EXEMPT_EXACT = {
        "/api/auth/setup",
        "/api/auth/signup",
        "/api/auth/login",
        "/api/auth/logout",
        "/api/auth/status",
        "/api/auth/features",
        "/api/auth/settings",
        "/api/auth/integrations/presets",
        # #764: the login page is PRE-AUTH and reads its (cosmetic-only) animated
        # background source from this GET. It returns ONLY {source, photo_url} —
        # a validated enum + optional URL — never anything sensitive, so it is
        # safe to expose without a session (like /api/auth/status / /login).
        "/api/auth/login-background",
        "/api/health",
        # Engine-reachability probe (doctor script, monitoring, the engine-status banner pre-login).
        # Vault-free and user-free: engine up/down + a connection-error string — no game state.
        "/api/orwell/health",
        # ORW-971: held seasons and owed season-start steps, for deploy/orwell-doctor.sh (no login there). The handler answers a DIRECT loopback connection only and
        # sends every other caller to require_admin; owner ids, ages, counts and machine words, never game or cast content.
        "/api/admin/season-holds",
        "/api/admin/provider-credit",
        "/api/admin/fe-state",   # ORW-1475: standby/promoted + turns in flight, for the update's slot manager (direct loopback only, else admin)
        "/api/admin/update-health-turn",   # ORW-1475: one model-free turn on a new front end before it gets players (same gate)
        # ORW-1470: casting steps still open (substitute in place, retry pending or gave up), for the doctor. Direct loopback only, else require_admin; kinds, ids and counts.
        "/api/admin/cast-open-faults",
        # ORW-396: the client failure beacon (POST) promises "always 204": it must work logged-out (login page / expired session).
        # Already per-client rate-limited and field-capped in the handler; it logs three clipped strings and touches no game data.
        "/api/orwell/fe-report",
        "/api/version",
        "/login",
        # The local-HTTPS CA root (feature 0074): a fresh device must fetch + trust this PUBLIC cert
        # before it can reach the UI over HTTPS without a warning, so it cannot require a session.
        "/orwell-local-ca.crt",
    }
    AUTH_EXEMPT_PREFIXES = [
        "/static",
        # Gateway webhooks: messaging platforms POST here without a session cookie.
        # Identity is proven by the pairing store inside the handler — unpaired
        # identities never reach the engine.  /gateway/pair/verify and /gateway/status
        # do require auth (handled by their own guards), so only the webhook prefix is
        # exempted here.
        "/gateway/webhook/",
    ]
    # Dynamic paths whose own handler proves identity via a path-embedded
    # secret instead of the session/bearer auth. The route handler at
    # routes/task_routes.py validates the per-task `webhook_token` itself
    # and returns 404 on mismatch, so the path is the credential — the
    # UI labels these URLs "no auth needed" precisely because external
    # callers (Zapier, n8n, curl) can't supply a session cookie. Without
    # this exemption AuthMiddleware rejects every POST with 401 before
    # the token is ever checked.
    import re as _re
    AUTH_EXEMPT_PATTERNS = [
        _re.compile(r"^/api/tasks/[^/]+/webhook/[^/]+/?$"),
    ]

    def _is_auth_exempt(path: str) -> bool:
        if path in AUTH_EXEMPT_EXACT:
            return True
        if any(path.startswith(p) for p in AUTH_EXEMPT_PREFIXES):
            return True
        return any(p.match(path) for p in AUTH_EXEMPT_PATTERNS)

    # In-memory token cache: prefix → list[(token_id, token_hash, owner, scopes)]. The DB
    # query was running on every API-bearer request and scanning bcrypt
    # checks linearly. With this cache, we hit the DB only when the cache
    # version bumps (token created/revoked) — see _token_cache_invalidate
    # in app.state, called by routes/api_token_routes.
    _token_cache: dict = {}
    _token_cache_lock = _asyncio.Lock()
    _token_cache_dirty = True

    def _token_cache_invalidate():
        nonlocal_dict = app.state.__dict__
        nonlocal_dict["_token_cache_dirty"] = True
    app.state.invalidate_token_cache = _token_cache_invalidate
    app.state._token_cache = _token_cache
    app.state._token_cache_dirty = True

    def _refresh_token_cache():
        """Rebuild the prefix→[(id,hash)] map from the DB."""
        from collections import defaultdict
        new_map = defaultdict(list)
        db = SessionLocal()
        try:
            rows = db.query(ApiToken).filter(ApiToken.is_active == True).all()
            for r in rows:
                scopes = [s.strip() for s in (getattr(r, "scopes", "") or "chat").split(",") if s.strip()]
                new_map[r.token_prefix].append((r.id, r.token_hash, getattr(r, "owner", None), scopes))
        finally:
            db.close()
        _token_cache.clear()
        _token_cache.update(new_map)
        app.state._token_cache_dirty = False

    # Direct-loopback-only check (excludes proxy/tunnel-forwarded requests — cloudflared
    # connects to the app FROM 127.0.0.1, so without this a tunneled request would look
    # like loopback and could bypass auth). Shared with routes/auth_routes.py's SEC-1
    # first-run-setup gate so the two loopback trust decisions can't drift apart.
    from core.middleware import is_trusted_loopback as _is_trusted_loopback

    from core.middleware import PureDispatchMiddleware as _PureDispatch

    class AuthMiddleware(_PureDispatch):  # ORW-175: pure ASGI; its dispatch only answers or passes on, so it runs unchanged
        async def dispatch(self, request: Request, call_next):
            path = request.url.path
            # A genuine CORS preflight (OPTIONS + Access-Control-Request-Method)
            # carries no credentials by design and must reach CORSMiddleware to be
            # answered. AuthMiddleware is the outermost middleware, so gating the
            # preflight on auth 401s it before CORS can respond -- which blocks
            # every cross-origin browser/WebView client before the real request
            # is sent. Let real preflights through (only OPTIONS w/ the ACRM
            # header; never a credentialed request).
            if is_cors_preflight(request.method, request.headers):
                return await call_next(request)
            if _is_auth_exempt(path):
                return await call_next(request)
            # ORW-179: the tool layer's IN-PROCESS call (core.internal_call). Its mark lives in the ASGI
            # scope, which no network request can set; there is no token or header that opens this, and
            # it is never honoured in the game build. The tool acts for its owner only if that account
            # exists; otherwise it is the reserved "internal-tool" identity. Authorization stays per route.
            from core.internal_call import in_process_caller as _in_process_caller
            _caller = _in_process_caller(request)
            if _caller is not None:
                _auth_mgr = getattr(request.app.state, "auth_manager", None) or auth_manager
                if _caller.owner and _caller.owner in getattr(_auth_mgr, "users", {}):
                    request.state.current_user = _caller.owner
                else:
                    request.state.current_user = "internal-tool"
                request.state.api_token = False
                return await call_next(request)
            # Allow DIRECT localhost requests (internal service calls from
            # heartbeats etc.). Tunnel/proxy-forwarded requests are excluded by
            # _is_trusted_loopback so LOCALHOST_BYPASS can't be abused over a
            # Cloudflare tunnel / reverse proxy. Keep LOCALHOST_BYPASS=false for
            # network-exposed deployments regardless.
            if LOCALHOST_BYPASS and _is_trusted_loopback(request):
                return await call_next(request)
            if not auth_manager.is_configured:
                # No users yet — redirect to login for first-time setup
                if not path.startswith("/api/"):
                    return RedirectResponse(url="/login", status_code=302)
                return JSONResponse(status_code=401, content={"error": "Setup required"})

            # --- Bearer token auth (API tokens for external integrations) ---
            auth_header = request.headers.get("authorization", "")
            if auth_header.startswith("Bearer ody_"):
                raw_token = auth_header[7:]
                # Sanity check: tokens are "ody_" + 43 chars of base64
                if len(raw_token) < 12 or len(raw_token) > 100:
                    return JSONResponse(status_code=401, content={"error": "Invalid API token"})
                prefix = raw_token[:8]
                try:
                    if app.state._token_cache_dirty:
                        async with _token_cache_lock:
                            if app.state._token_cache_dirty:
                                await _asyncio.to_thread(_refresh_token_cache)
                    candidates = list(_token_cache.get(prefix, ()))
                    matched_id = None
                    matched_owner = None
                    matched_scopes = []
                    for tid, thash, owner, scopes in candidates:
                        if _bcrypt.checkpw(raw_token.encode(), thash.encode()):
                            matched_id = tid
                            matched_owner = owner
                            matched_scopes = scopes or []
                            break
                    if matched_id:
                        # Update last_used_at off the hot path. Doing it
                        # inline used to keep the request open across an
                        # extra commit; do it fire-and-forget instead.
                        async def _touch_last_used(tid: str):
                            def _do():
                                _db = SessionLocal()
                                try:
                                    _db.query(ApiToken).filter(ApiToken.id == tid).update(
                                        {"last_used_at": datetime.utcnow()}
                                    )
                                    _db.commit()
                                finally:
                                    _db.close()
                            try:
                                await _asyncio.to_thread(_do)
                            except Exception:
                                pass
                        _asyncio.create_task(_touch_last_used(matched_id))
                        # Keep bearer-token callers out of normal cookie/user
                        # routes. API-aware routes can read api_token_owner.
                        request.state.current_user = "api"
                        request.state.api_token = True
                        request.state.api_token_id = matched_id
                        request.state.api_token_owner = matched_owner
                        request.state.api_token_scopes = matched_scopes
                        return await call_next(request)
                except Exception:
                    logger.warning("API token auth error", exc_info=False)
                # Invalid bearer token — reject immediately
                return JSONResponse(status_code=401, content={"error": "Invalid API token"})

            # --- Cookie-based session auth ---
            token = request.cookies.get(SESSION_COOKIE)
            if not auth_manager.validate_token(token):
                if path.startswith("/api/"):
                    return JSONResponse(status_code=401, content={"error": "Not authenticated"})
                return RedirectResponse(url="/login", status_code=302)

            # Attach current username to request state for downstream routes
            request.state.current_user = auth_manager.get_username_for_token(token)
            request.state.api_token = False
            return await call_next(request)

    app.add_middleware(AuthMiddleware)
    logger.info("Auth middleware enabled (AUTH_ENABLED=true)")
else:
    logger.info("Auth middleware disabled (set AUTH_ENABLED=true to enable)")

# ORW-1050: outermost, so the duration covers auth + every inner middleware.
from core.middleware import AccessTimingMiddleware
app.add_middleware(AccessTimingMiddleware)

# ========= STATIC FILES =========
os.makedirs(STATIC_DIR, exist_ok=True)


def _build_stamp_enabled() -> bool:
    """ORW-146: build-stamped static URLs need a real build id; "unknown" (no git) or ORWELL_STATIC_IMMUTABLE=0
    (local dev with uncommitted edits, where the SHA does not move) leaves every asset on `no-cache`."""
    if os.environ.get("ORWELL_STATIC_IMMUTABLE", "1").strip().lower() in ("0", "false", "no", "off"):
        return False
    from src.orwell_version import get_build as _b
    return _b() not in ("", "unknown")


def _is_build_stamped(scope) -> bool:
    if not _build_stamp_enabled():
        return False
    from urllib.parse import parse_qs
    from src.orwell_version import get_build as _b
    qs = parse_qs((scope.get("query_string") or b"").decode("latin-1"))
    return qs.get("b", [None])[-1] == _b()


class _RevalidatingStatic(StaticFiles):
    """Serve static assets normally, but force the browser to REVALIDATE
    source files (.js/.css/.html) on every load instead of serving a stale
    copy from disk cache. The app ships raw ES modules with no build step or
    versioned URLs, so browsers were caching modules across deploys — a code
    change wouldn't appear without a manual hard-refresh. `no-cache` keeps the
    cached bytes but requires a conditional request; unchanged files still
    return a cheap 304 (ETag/Last-Modified are preserved)."""

    async def get_response(self, path, scope):
        resp = await self._asset_response(path, scope)
        if resp is None:
            resp = await super().get_response(path, scope)
        if path.startswith("_bundle/") and resp.status_code == 200:
            # ORW-1015: a bundle's name carries its content hash, so it can never change under that name.
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            return resp
        if path.endswith((".js", ".css", ".html")):
            resp.headers["Cache-Control"] = "no-cache"
            if _is_build_stamped(scope) and resp.status_code == 200:
                # ORW-146: a URL the shell stamped with THIS build's id (`?b=<build>`) can never change
                # content while that build runs, and a deploy changes the id, so the browser may keep it
                # for a year with no conditional request at all.
                resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp


    async def _asset_response(self, path, scope):
        """ORW-1015: a generated classic-script bundle, or a minified stylesheet; None = serve the file as it is (also on any doubt)."""
        from src import static_assets as _sa
        if not _sa.bundling_enabled():
            return None
        from starlette.responses import Response
        if path.startswith(_sa.BUNDLE_PREFIX):
            body = _sa.get_bundle(path[len(_sa.BUNDLE_PREFIX):])
            if body is None:
                # a bundle named by a page shell from before a restart: rebuild the shells, then look again
                for page in ("index.html",):
                    try:
                        _html_template(os.path.join(STATIC_DIR, page))
                    except Exception:  # failsoft-ok: a miss stays a 404
                        pass
                body = _sa.get_bundle(path[len(_sa.BUNDLE_PREFIX):])
            if body is None:
                return Response("not found", status_code=404, media_type="text/plain")
            return Response(body, media_type="text/javascript")
        if path.endswith(".css") and ".." not in path:
            hit = _sa.minified_css_file(os.path.join(STATIC_DIR, path))
            if hit is None:
                return None
            body, etag = hit
            inm = dict(scope.get("headers") or []).get(b"if-none-match", b"").decode("latin-1")
            if etag in [t.strip() for t in inm.split(",")]:
                return Response(status_code=304, headers={"ETag": etag})
            return Response(body, media_type="text/css", headers={"ETag": etag})
        return None


# ORW-164 S1: gzip ONLY the static mount (text assets >= 1000 B when the client sends Accept-Encoding:
# gzip). NEVER whole-app: GZipMiddleware would buffer the SSE chat stream / WS mirror. The wrapper sits
# outside _RevalidatingStatic, so Cache-Control: no-cache, ETag and 304 pass through untouched.
from starlette.middleware.gzip import GZipMiddleware  # noqa: E402

app.mount(
    "/static",
    GZipMiddleware(_RevalidatingStatic(directory="static"), minimum_size=1000),
    name="static",
)

# ========= GENERATED IMAGES =========
@app.get("/api/generated-image/{filename}")
async def serve_generated_image(filename: str, request: Request):
    """Serve generated images from the data directory."""
    img_path = resolve_generated_image_path(filename)
    # SECURITY: filename is the only key, so anyone who knows / guesses a
    # 12-hex content hash could pull another user's image bytes. Require
    # auth and verify ownership via the gallery row (when one exists).
    #
    # G3 (2026-07-22 gap audit): this check must fail CLOSED, not open. An unexpected error while
    # resolving ownership (get_current_user, SessionLocal(), or the ORM query itself — e.g. a
    # SQLite "database is locked" contention error) used to fall through a bare
    # `except Exception: pass` and serve the image bytes UNCONDITIONALLY — the failure path was
    # MORE permissive than the success path, a silent violation of the cross-user isolation
    # guarantee CLAUDE.md calls "first-class... alongside the Vault Wall." Now: log at WARNING,
    # record a RED-eligible soft-failure event (#1599), and REFUSE the request (404 — never
    # confirm existence, matching the sibling ownership-mismatch branch below).
    try:
        from src.auth_helpers import get_current_user
        from core.database import SessionLocal as _SL, GalleryImage as _GI
        _user = get_current_user(request)
        if _user:
            _db = _SL()
            try:
                _row = _db.query(_GI).filter(_GI.filename == filename).first()
                # Generated-but-not-yet-imported images have no row → allow.
                # Row exists with a different owner → 404 (don't confirm existence).
                if _row is not None and _row.owner and _row.owner != _user:
                    raise HTTPException(status_code=404, detail="Image not found")
            finally:
                _db.close()
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(
            "generated-image ownership check failed — refusing to serve %r (fail-closed): %s",
            filename, e, exc_info=False,
        )
        from src import log_rings
        log_rings.record_soft_failure("image:ownership-check-failed", e, filename=filename)
        raise HTTPException(status_code=404, detail="Image not found")
    ext = filename.rsplit('.', 1)[-1].lower()
    mime = {
        "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
        "webp": "image/webp", "gif": "image/gif",
        "mp4": "video/mp4", "mov": "video/quicktime", "webm": "video/webm",
        "mkv": "video/x-matroska", "m4v": "video/mp4",
    }.get(ext, "application/octet-stream")
    # Generated-image filenames are content hashes → the bytes for a given
    # filename never change. Cache them hard so the gallery doesn't
    # re-download every full-size image each time it's opened. `immutable`
    # tells the browser it never needs to revalidate within the max-age.
    return FileResponse(
        str(img_path),
        media_type=mime,
        headers=GENERATED_IMAGE_HEADERS,
    )

# ========= YOUTUBE INIT =========
# ORW-170: the transcript library is imported on the first transcript fetch (init_youtube runs lazily), not at boot.
import services.youtube  # noqa: F401  (the cheap handler module only)

# ========= RAG (vector document RAG) =========
# VectorRAG (ChromaDB-backed personal-document semantic search). Initialized
# lazily via get_rag_manager() — returns None if ChromaDB isn't reachable
# (no server running on the configured host:port), in which case personal-doc
# routes return a clean 503 instead of busy-retrying every request.
#
# Note: this was previously hardcoded off because chromadb 1.4.1 / pydantic
# 2.12 were mutually incompatible at the time. With the current pins
# (chromadb 1.5.x + pydantic 2.13.x) the init works and Personal Docs
# (POST /api/personal/add_directory etc.) is functional again.
from src.rag_singleton import get_rag_manager
rag_manager = get_rag_manager()
rag_available = rag_manager is not None
if rag_available:
    logger.info("Vector document RAG initialized")
else:
    logger.debug(  # ORW-1027: expected on the game build (no ChromaDB); the one startup summary line below says so
        "Vector document RAG not available at startup "
        "(ChromaDB may not be reachable yet — routes will retry lazily)"
    )

# ========= IMPORT CONFIG =========
from src.config import config

# ========= COMPONENT INITIALIZATION =========
from src.app_initializer import initialize_managers

components = initialize_managers(BASE_DIR, rag_manager)

session_manager   = components["session_manager"]
app.state.session_manager = session_manager   # ORW-1475: the update's health turn
from src.assistant_log import set_session_manager as _set_asst_sm
_set_asst_sm(session_manager)
memory_manager    = components["memory_manager"]
memory_vector     = components.get("memory_vector")
upload_handler    = components["upload_handler"]
personal_docs_mgr = components["personal_docs_manager"]
api_key_manager   = components["api_key_manager"]
preset_manager    = components["preset_manager"]
chat_processor    = components["chat_processor"]
research_handler  = components["research_handler"]
chat_handler      = components["chat_handler"]
model_discovery   = components["model_discovery"]
skills_manager    = components["skills_manager"]

# TTS
from services.tts import get_tts_service

tts_service = get_tts_service()
logger.info("TTS service initialized (provider managed via admin settings)")

# ========= EXCEPTION HANDLERS =========
@app.exception_handler(SessionNotFoundError)
async def session_not_found_handler(request: Request, exc: SessionNotFoundError):
    return JSONResponse(status_code=404, content={"error": "SESSION_NOT_FOUND", "message": str(exc)})

@app.exception_handler(InvalidFileUploadError)
async def invalid_file_upload_handler(request: Request, exc: InvalidFileUploadError):
    return JSONResponse(status_code=400, content={"error": "INVALID_FILE_UPLOAD", "message": str(exc)})

@app.exception_handler(LLMServiceError)
async def llm_service_error_handler(request: Request, exc: LLMServiceError):
    return JSONResponse(status_code=502, content={"error": "LLM_SERVICE_ERROR", "message": str(exc)})

@app.exception_handler(WebSearchError)
async def web_search_error_handler(request: Request, exc: WebSearchError):
    return JSONResponse(status_code=502, content={"error": "WEB_SEARCH_ERROR", "message": str(exc)})

# ========= WEBHOOK MANAGER =========
from src.webhook_manager import WebhookManager

webhook_manager = WebhookManager(api_key_manager=api_key_manager)

# ========= INCLUDE ROUTERS =========
# Game build (feature 0032): inherited workspace verticals mount through mount_optional,
# so a dropped vertical's router is never registered (its endpoints 404 server-side) under
# the game build; the game keep-set is always mounted.
from src.settings import mount_optional

# Auth
auth_router = setup_auth_routes(auth_manager)
app.include_router(auth_router)

# Uploads
from routes.upload_routes import setup_upload_routes
upload_router, upload_cleanup_func = setup_upload_routes(upload_handler)
app.include_router(upload_router)
upload_cleanup_task = None

# Emoji SVG proxy (same-origin, lazy-cached Twemoji) — lets the chat render
# emojis as flat SVG instead of system color glyphs.
from routes.emoji_routes import setup_emoji_routes
app.include_router(setup_emoji_routes())

from routes.workspace_routes import setup_workspace_routes
app.include_router(setup_workspace_routes())

# Big Brother game (orwell engine bridge): onboarding + in-character chat.
from routes.orwell_routes import setup_orwell_routes
app.include_router(setup_orwell_routes())

# /play: the new React front end, served beside the classic UI (own routes only; no shared state).
from routes.play_routes import setup_play_routes
app.include_router(setup_play_routes())

# Multi-platform gateway (feature 0072): lets a player reach their game from messaging
# platforms (Telegram, etc.) over the Vault-free MCP player channel.
# Mounted unconditionally — the Telegram adapter is a no-op when TELEGRAM_BOT_TOKEN is
# absent, so the routes register (and tests can exercise them) without a live token.
from routes.gateway_routes import setup_gateway_routes
app.include_router(setup_gateway_routes())

# Sessions
from routes.session_routes import setup_session_routes
session_config = {"REQUEST_TIMEOUT": REQUEST_TIMEOUT, "OPENAI_API_KEY": OPENAI_API_KEY, "SESSIONS_FILE": SESSIONS_FILE}
app.include_router(setup_session_routes(session_manager, session_config, webhook_manager=webhook_manager))

# Admin Danger Zone wipes (Settings → System → Danger Zone)
from routes.admin_wipe_routes import setup_admin_wipe_routes
app.include_router(setup_admin_wipe_routes(session_manager))

# Admin provider switch (ORW-199) — re-point running game sessions at another endpoint/model
from routes.admin_provider_routes import setup_admin_provider_routes
app.include_router(setup_admin_provider_routes(session_manager))

# Admin transcript retrieval (Feature 0053, ruling #14) — quiet, read-only debug
# access to any user's chat transcripts. Behind require_admin; no game-chrome surface.
from routes.admin_transcript_routes import setup_admin_transcript_routes
app.include_router(setup_admin_transcript_routes())

# Calibration instrumentation — admin read over the per-season outcome log (Vault-free public
# outcomes; "gather playtest data first" lane). Behind require_admin; read-only; no game chrome.
from routes.admin_calibration_routes import setup_admin_calibration_routes
app.include_router(setup_admin_calibration_routes())

# Admin Health & Logs (Lane G1) — aggregated engine/FE health + the engine's recent-failure
# ring + the secrets-redacted debug bundle. Behind require_admin; read-only by construction.
from routes.admin_health_routes import setup_admin_health_routes, setup_admin_status_page
app.include_router(setup_admin_health_routes())
from routes.update_health_routes import setup_update_health_routes  # ORW-1475
app.include_router(setup_update_health_routes())
app.include_router(setup_admin_status_page())  # G1b: the self-contained ops page at /admin/status
from routes.admin_live_check_routes import setup_admin_live_check_routes  # ORW-1145: deploy hold + pre-cast test account for a dev live check
app.include_router(setup_admin_live_check_routes())

# Admin one-click Update — pull latest → rebuild engine → refresh FE deps → restart both. The
# operator's deploy-merged-fixes button on the admin status page. Behind require_admin; the
# command is FIXED (no user input); runs detached / fire-and-forget so the self-restart doesn't
# kill it mid-flight (prefers the privilege-safe G19b root flag trigger when installed).
from routes.admin_update_routes import setup_admin_update_routes
app.include_router(setup_admin_update_routes())

# Admin Factory Reset (OOBE) — wipe everything to exact first-run state, KEEP the API-key/LLM
# provider config (never touches data/.env). The operator's "clear all context/db/mcp/settings"
# button on the admin status page. Behind require_admin; FIXED argv (no user input); the
# destructive run demands a type-"RESET" confirmation in the browser and prefers the
# privilege-safe root flag trigger (orwell-ops-factory-reset.path) when installed.
from routes.admin_reset_routes import setup_admin_reset_routes
app.include_router(setup_admin_reset_routes())

# Admin Update + Reset (keep API keys) — the combined middle tier of the three maintenance
# controls (Update · Update + Reset · Reset). Pull latest + rebuild, THEN reset to first-run OOBE
# while PRESERVING the API-key/LLM provider config (never touches data/.env). Behind require_admin;
# FIXED argv (no user input); the destructive run demands a type-"RESET" confirmation in the
# browser and prefers the privilege-safe root flag trigger (orwell-ops-update-reset.path) when
# installed. Fail-closed: a failed update never proceeds to the wipe (see orwell-update-reset.sh).
from routes.admin_update_reset_routes import setup_admin_update_reset_routes
app.include_router(setup_admin_update_reset_routes())

# Admin ops-status — the read side of the ops-progress lane. Every privileged ops button (Update,
# Factory Reset (OOBE), Update+Reset) has its deploy script publish step-by-step progress to
# data/ops/<action>-status.json; this admin-gated, Vault-free, read-only endpoint surfaces the
# latest status so the status page renders a live timeline that survives the services restart.
from routes.admin_ops_status_routes import setup_admin_ops_status_routes
app.include_router(setup_admin_ops_status_routes())

# Admin Public deployment ("Connect to the internet", feature 0068 / ADR 0007) — the operator
# console over the 0067 public-exposure floor. Apply VALIDATES the proposed public profile with
# assert_public_profile_safe (fail closed → 400, writing nothing), then drops the non-secret config
# + a transient mode-0600 cloudflared connector token + the existence-only flag the root ops watcher
# consumes (same privilege-safe seam as Update). The token is write-only and NEVER echoed by any GET.
from routes.admin_public_deployment_routes import setup_admin_public_deployment_routes
app.include_router(setup_admin_public_deployment_routes())

# Admin Local HTTPS ("Local HTTPS" card, feature 0074 / ADR 0014) — the operator console over the
# on-box TLS terminator (Caddy). Apply sanitises the proposed host names, then drops the non-secret
# config + a transient mode-0600 DNS API token + the existence-only flag the root ops watcher consumes
# (orwell-ops-tls). The token is write-only and NEVER echoed by any GET.
from routes.admin_tls_routes import setup_admin_tls_routes
app.include_router(setup_admin_tls_routes())

# The local CA's PUBLIC root certificate, so a fresh device can trust it ONCE and reach
# https://orwell.lan (and the LAN IP) with no browser warning. UNAUTHENTICATED by design (the path is
# in AUTH_EXEMPT_EXACT above) — it is a public certificate, not a secret, and a device must fetch +
# trust it BEFORE it can log in over HTTPS. Served only when the terminator has exported it
# (data/tls/local-ca.crt); 404 otherwise.
from routes.local_ca_routes import setup_local_ca_routes
app.include_router(setup_local_ca_routes())

# Memory / Skills — the front-end's own memory + skills verticals. Dropped under the game
# build: the engine's soul/Vault (0023/0024) is the only memory; no parallel store. The
# routers are still built (codex borrows memory_router below) but not mounted.
from routes.memory_routes import setup_memory_routes
memory_router = setup_memory_routes(memory_manager, session_manager, memory_vector=memory_vector)
mount_optional(app, "memory", memory_router)
from routes.skills_routes import setup_skills_routes
mount_optional(app, "skills", setup_skills_routes(skills_manager))

# Chat
from routes.chat_routes import setup_chat_routes
app.include_router(setup_chat_routes(
    session_manager, chat_handler, chat_processor,
    memory_manager, research_handler, upload_handler,
    memory_vector=memory_vector,
    webhook_manager=webhook_manager,
    skills_manager=skills_manager,
))

# WebSocket Phase-1 (ADR 0017 / docs/design/websocket-phase1-protocol.md) — one multiplexed socket
# per canonical session (browser ↔ FE). The route is always registered; the client ATTEMPTS the
# upgrade in the game build, which is WebSocket-ONLY (ORW-44, 2026-11-12: the ORWELL_WS_TRANSPORT rollback flag and the SSE/poll
# fallback are gone from the game build; the non-game build keeps SSE/poll). The socket reuses the existing
# agent_runs / canonical-binding helpers.
from routes.ws_routes import setup_ws_routes
app.include_router(setup_ws_routes())

# Research (background deep-research tasks) — dropped under the game build.
from routes.research_routes import setup_research_routes
mount_optional(app, "deep_research", setup_research_routes(research_handler, session_manager=session_manager))

# History
from routes.history_routes import setup_history_routes
app.include_router(setup_history_routes(session_manager))

# Web Search — dropped under the game build (distinct from conversation/session search).
from routes.search_routes import setup_search_routes
mount_optional(app, "web_search", setup_search_routes(config))

# Presets
from routes.preset_routes import setup_preset_routes
app.include_router(setup_preset_routes(preset_manager))

# Diagnostics
from routes.diagnostics_routes import setup_diagnostics_routes
app.include_router(setup_diagnostics_routes(rag_manager, rag_available, research_handler))

# Cleanup
from routes.cleanup_routes import setup_cleanup_routes
app.include_router(setup_cleanup_routes(session_manager))

# Personal docs
from routes.personal_routes import setup_personal_routes
app.include_router(setup_personal_routes(personal_docs_mgr, rag_manager, rag_available))

# Embedding model management
from routes.embedding_routes import setup_embedding_routes
app.include_router(setup_embedding_routes())

# Models
from routes.model_routes import setup_model_routes
app.include_router(setup_model_routes(model_discovery))

# GitHub Copilot device-flow login — dropped under the game build.
from routes.copilot_routes import setup_copilot_routes
mount_optional(app, "copilot", setup_copilot_routes())

# Voice (TTS/STT) — kept in the tree but gated by the "voice" flag (off by default;
# feature 0032 §4.5). Enable the flag to restore spoken house / Diary Room immersion.
from routes.tts_routes import setup_tts_routes
mount_optional(app, "voice", setup_tts_routes(tts_service))

from services.stt import get_stt_service
stt_service = get_stt_service()
from routes.stt_routes import setup_stt_routes
mount_optional(app, "voice", setup_stt_routes(stt_service))
logger.info("STT service initialized (provider managed via settings)")

# Documents (artifacts/canvas) — dropped under the game build (router still built for
# codex below). Distinct from the game's portrait image-gen path, which is kept.
from routes.document_routes import setup_document_routes
document_router = setup_document_routes(session_manager, upload_handler)
mount_optional(app, "documents", document_router)

# Signatures (reusable image stamps) — dropped under the game build.
from routes.signature_routes import setup_signature_routes
mount_optional(app, "signature", setup_signature_routes())

# Gallery (workspace image library) — dropped under the game build.
from routes.gallery_routes import setup_gallery_routes
mount_optional(app, "gallery", setup_gallery_routes())

# Persisted image-editor drafts — dropped under the game build (the image editor goes).
from routes.editor_draft_routes import setup_editor_draft_routes
mount_optional(app, "document_editor", setup_editor_draft_routes())

# Scheduled tasks + event bus
from src.task_scheduler import TaskScheduler
task_scheduler = TaskScheduler(session_manager)
from src.event_bus import set_task_scheduler
set_task_scheduler(task_scheduler)
from routes.task_routes import setup_task_routes
mount_optional(app, "tasks", setup_task_routes(task_scheduler))

from routes.assistant_routes import setup_assistant_routes
app.include_router(setup_assistant_routes(task_scheduler))

# Calendar (CalDAV) — dropped under the game build (router still built for codex below).
from routes.calendar_routes import setup_calendar_routes
calendar_router = setup_calendar_routes()
mount_optional(app, "calendar", calendar_router)

# Shell (arbitrary command execution) — DROPPED under the game build. This is the live
# /api/shell/exec + /api/shell/stream surface; gating registration removes it server-side
# (404 for everyone, admins included), not just hiding the button (feature 0032 §2).
from routes.shell_routes import setup_shell_routes
mount_optional(app, "shell", setup_shell_routes())

# Cookbook (model download/serve/cache) — dropped under the game build.
from routes.cookbook_routes import setup_cookbook_routes
mount_optional(app, "cookbook", setup_cookbook_routes())

# Hardware model fitting (cookbook "What Fits?" tab) — dropped under the game build.
from routes.hwfit_routes import setup_hwfit_routes
mount_optional(app, "hwfit", setup_hwfit_routes())

# Model A/B Comparison — dropped under the game build.
from routes.compare_routes import setup_compare_routes
mount_optional(app, "compare", setup_compare_routes(session_manager))

# User Preferences
from routes.prefs_routes import setup_prefs_routes
app.include_router(setup_prefs_routes())

# Backup (export/import user data)
from routes.backup_routes import setup_backup_routes
app.include_router(setup_backup_routes(memory_manager, preset_manager, skills_manager))

from routes.font_routes import setup_font_routes
app.include_router(setup_font_routes())


# MCP (Model Context Protocol)
from src.mcp_manager import McpManager
from src.agent_tools import set_mcp_manager
from routes.mcp_routes import setup_mcp_routes

mcp_manager = McpManager()
set_mcp_manager(mcp_manager)
app.include_router(setup_mcp_routes(mcp_manager))
logger.info("MCP routes initialized")

# AI Interaction tools (debates, pipelines, self-managing AI, UI control)
from src.ai_interaction import set_session_manager as set_ai_session_manager, set_memory_manager as set_ai_memory_manager, set_rag_manager as set_ai_rag_manager
set_ai_session_manager(session_manager)
set_ai_memory_manager(memory_manager, memory_vector)
set_ai_rag_manager(rag_manager, personal_docs_mgr)
logger.info("AI interaction tools initialized (session, memory, RAG, UI control)")

# Webhooks (+ external /api/v1/chat) — dropped under the game build.
from routes.webhook_routes import setup_webhook_routes
mount_optional(app, "webhooks", setup_webhook_routes(webhook_manager, auth_manager, session_manager, api_key_manager))

# API Tokens
from routes.api_token_routes import setup_api_token_routes
app.include_router(setup_api_token_routes())

logger.info("Webhook & API token routes initialized")

# Notes (Google Keep-style notes/todos) — dropped under the game build.
from routes.note_routes import setup_note_routes
mount_optional(app, "notes", setup_note_routes(task_scheduler))

# Email — dropped under the game build (router still built for codex below).
# ORW-169 slice 2: the email router module (~0.5 s to import) is only imported when email or codex (which
# borrows its helpers) is enabled; the game build drops both, so it is neither imported nor built.
from src.settings import is_feature_enabled as _is_feature_enabled
if _is_feature_enabled("email") or _is_feature_enabled("codex"):
    from routes.email_routes import setup_email_routes
    email_router = setup_email_routes()
    mount_optional(app, "email", email_router)
else:
    email_router = None

# Codex integration — HTTP surface for the Codex plugin/MCP bridge. Reuses
# api_token scopes (todos:read|write, email:read|draft|send) so external
# Codex sessions can only touch the data the user explicitly allowed. Mounted
# AFTER email so the codex_routes can borrow the email router for shared
# search/threading helpers.
from routes.codex_routes import setup_codex_routes, setup_claude_routes
mount_optional(app, "codex", setup_codex_routes(
    email_router=email_router,
    memory_router=memory_router,
    calendar_router=calendar_router,
    document_router=document_router,
))
mount_optional(app, "codex", setup_claude_routes())

# Bitwarden/Vaultwarden password-manager integration — dropped under the game build
# (W3: an admin-gated, password-handling, subprocess-spawning surface the game has no
# use for; this is the inherited workspace's vault, not the engine's Vault store).
from routes.vault_routes import setup_vault_routes
mount_optional(app, "vault", setup_vault_routes())

# Contacts (CardDAV) — dropped under the game build.
from routes.contacts_routes import setup_contacts_routes
mount_optional(app, "contacts", setup_contacts_routes())

# Companion pairing — dropped under the game build.
from companion import setup_companion_routes
mount_optional(app, "companion", setup_companion_routes())

# ========= ROUTES (kept in app.py) =========

# ORW-175: the processed page shell is cached in memory and only the per-request CSP nonce is substituted.
# The key covers everything the processing reads: the file (path + mtime + size), the build id, and the
# build/ws-transport flags plus the dropped-script set (which carries the voice flag).
_HTML_TEMPLATE_CACHE: Dict[tuple, str] = {}


# ORW-146: classic <script src> and stylesheet <link href> URLs under /static get `?b=<build>`, so
# _RevalidatingStatic can serve them `immutable` for a year and a deploy (new build id) busts them. ES-module
# tags and modulepreload are left alone: modules import each other by bare path, and a second URL for the same
# module would load it twice.
_STAMP_RE = re.compile(
    r'(<script (?:defer )?src="|<link rel="stylesheet" href=")(/static/[^"?#]+\.(?:js|css))(")')


def _stamp_static_urls(html: str, build: str) -> str:
    if not _build_stamp_enabled():
        return html
    import urllib.parse as _up
    q = _up.quote(build, safe="")
    # ORW-1015: the hand-edited `?v=<date>` cache busters (game-trim.css, three deferred scripts) give way to the build stamp, so they too are immutable
    html = re.sub(r'((?:<script defer src="|<link rel="stylesheet" href=")/static/[^"?#]+\.(?:js|css))\?v=\d+(")', r"\1\2", html)
    return _STAMP_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}?b={q}{m.group(3)}", html)


def _html_template(file_path: str) -> str:
    """The page shell with every per-build transform applied and the `{{CSP_NONCE}}` placeholder still in place."""
    from src.orwell_version import get_build as _fe_build
    from src.settings import dropped_script_srcs, game_build_enabled, ws_transport_enabled
    st = os.stat(file_path)
    try:  # review of #2662: the shell bakes `data-zero-clocks` in, so the setting is part of the cache key
        from src.zero_clocks import zero_clocks_on
        _zc = bool(zero_clocks_on())
    except Exception:  # failsoft-ok: presentation-only flag
        _zc = False
    key = (file_path, st.st_mtime_ns, st.st_size, _fe_build(), game_build_enabled(), ws_transport_enabled(),
           tuple(dropped_script_srcs()), _zc)
    if not _build_stamp_enabled():  # ORW-1015: no real build id (local dev): an edited script must rebuild the bundle
        from src import static_assets as _sa0
        key = key + (_sa0.files_fingerprint(STATIC_DIR),)
    cached = _HTML_TEMPLATE_CACHE.get(key)
    if cached is not None:
        return cached
    _HTML_TEMPLATE_CACHE.clear()  # one live shell per process: a changed file or flag drops the stale entry
    with open(file_path, "r", encoding="utf-8") as f:
        html = f.read()
    # ORW-203: stamp the shell with the build that served it, so a stale cached shell can
    # detect (vs /api/version's "build") that a deploy happened and self-correct once.
    from src.orwell_version import get_build as _fe_build
    import html as _html_esc
    html = html.replace("{{BUILD_ID}}", _html_esc.escape(_fe_build(), quote=True))
    html = _stamp_static_urls(html, _fe_build())
    from src.settings import strip_dropped_scripts, game_build_enabled, ws_transport_enabled
    html = strip_dropped_scripts(html)
    if game_build_enabled():
        # Let client JS/CSS branch on the build honestly (game-framed copy, tips, holding
        # states) instead of guessing from engine reachability.
        html = html.replace("<body", '<body data-game-build="1"', 1)
        # ORW-379: "zero clocks" also means no real-world time on screen. The setting is read per page load; the
        # client hides the wall-clock bubble stamps and the hover that carries the real time.
        try:
            from src.zero_clocks import zero_clocks_on
            if zero_clocks_on():
                html = html.replace("<body", '<body data-zero-clocks="1"', 1)
        except Exception:  # failsoft-ok: presentation-only flag
            pass
        # WebSocket Phase-1 transport (ADR 0017/0018) server→client flag injection.
        # orwellWs.js reads body[data-ws-transport] to decide whether to attempt the WS
        # upgrade; it's a GAME-build concern (the mirror/HUD it ports live only here).
        # DEFAULT ON (since 2026-07-10, #1357): emit the attr whenever ws_transport_enabled()
        # is true — unset ⇒ attr PRESENT ⇒ the client engages WS; an explicit off/0/false ⇒
        # attr ABSENT ⇒ the page rolls back to the SSE/poll stack. Still flippable by env, no
        # code change needed.
        if ws_transport_enabled():
            html = html.replace("<body", '<body data-ws-transport="1"', 1)
        # UX audit J1-02: the composer placeholder names the APP ("Message Orwell…"),
        # which is out-of-voice in an immersive house — the player speaks to the
        # houseguests / Big Brother, not "Orwell". Swap to an in-voice prompt that
        # also signals the chat IS the game (you can speak OR act). Hits both the
        # visible placeholder and the data-default-placeholder restore target on the
        # textarea line; the full inherited workspace keeps "Message Orwell…".
        html = html.replace("Message Orwell...", "Say or do something…")
        # D6/W8: the game build is self-contained — no third-party CDN. KaTeX/Mermaid
        # render workspace math/diagrams the game's narration never produces; the only
        # jsdelivr references die here (and with them the whole origin).
        import re as _re2
        html = _re2.sub(r'^.*cdn\.jsdelivr\.net.*\n?', "", html, flags=_re2.MULTILINE)
    else:
        # C18/audit F8: the game-trim stylesheet hides workspace chrome — with the build OFF
        # (ORWELL_GAME_BUILD=0 debugging) the full workspace must come back, so strip the link.
        import re as _re
        html = _re.sub(r'<link[^>]*game-trim\.css[^>]*>\s*(<!--[^>]*-->)?', "", html, count=1)
    # ORW-1015: cacheable module URLs (import map) and one bundle per run of classic scripts; falls back to the page as is.
    from src import static_assets as _sa
    html = _sa.transform_page(html, STATIC_DIR, _fe_build(), _build_stamp_enabled(), tuple(dropped_script_srcs()))
    _HTML_TEMPLATE_CACHE[key] = html
    return html


def _serve_html_with_nonce(request: Request, file_path: str) -> HTMLResponse:
    """Serve an HTML file with the CSP nonce injected and (game build, feature 0032) the dropped
    verticals' <script> tags removed so their JS is never shipped. Template cached per ORW-175."""
    nonce = getattr(request.state, "csp_nonce", "")
    body = _html_template(file_path).replace("{{CSP_NONCE}}", nonce)
    # ORW-146: the shell is ~250 KB of text; gzip it for clients that accept it. Only this one buffered
    # response is compressed (never the SSE/WS paths).
    hdrs = getattr(request, "headers", None)  # some unit tests hand in a bare stub request
    if hdrs is not None and "gzip" in hdrs.get("accept-encoding", "").lower():
        import gzip as _gzip
        raw = _gzip.compress(body.encode("utf-8"), compresslevel=5)
        return HTMLResponse(raw, headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding",
                                          "Content-Length": str(len(raw))})
    return HTMLResponse(body, headers={"Vary": "Accept-Encoding"})

@app.get("/")
async def serve_index(request: Request):
    static_path = abs_join(BASE_DIR, "static/index.html")
    if os.path.exists(static_path):
        return _serve_html_with_nonce(request, static_path)
    root_path = abs_join(BASE_DIR, "index.html")
    if os.path.exists(root_path):
        return _serve_html_with_nonce(request, root_path)
    raise HTTPException(404, "index.html not found")

# Orwell game build: the per-tool deep-link routes (/notes, /calendar, /cookbook,
# /email, /memory, /gallery, /tasks, /library) were removed — those tools are not
# part of the game UI, and their entry points are hidden (static/css/game-trim.css).
# They can be restored by re-adding the routes here.

# W7 (2026-06-10 audit): the /backgrounds dev-prototype route was REMOVED. It was an
# unauthenticated sandbox page for background effects whose static/backgrounds.html
# was never vendored into this repo (the route 500'd) — a dev surface with no place
# in the game build. Restore it deliberately, behind game_build_enabled(), if the
# prototype page ever returns.

@app.get("/login")
async def serve_login(request: Request):
    if not AUTH_ENABLED:
        return RedirectResponse(url="/", status_code=302)
    return _serve_html_with_nonce(request, abs_join(BASE_DIR, "static/login.html"))

@app.get("/api/version")
async def get_version():
    # Day-numbered release version (MAJOR.DAY.N), stamped at deploy time into
    # frontend/BUILD_INFO.json by deploy/orwell-update.sh. See src/orwell_version.py
    # and docs/decisions/0026-day-numbered-release-versioning.md.
    from src.orwell_version import get_version as _fe_version
    from src.orwell_version import get_build as _fe_build
    # "build" = the deployed commit's short SHA (changes on EVERY deploy); the page shell compares its stamped copy against this (ORW-203).
    return {"version": _fe_version(), "build": _fe_build()}

@app.get("/api/health")
async def health_check() -> Dict[str, str]:
    return {"status": "healthy", "timestamp": datetime.utcnow().isoformat()}

@app.get("/api/ready")
async def readiness_check() -> JSONResponse:
    """Readiness / integrity self-check — DB, data dir, local-first storage.

    Unlike /api/health (liveness), this returns 503 unless every critical
    subsystem is whole, so an orchestrator can gate traffic on real readiness.
    """
    from src.readiness import check_readiness
    result = check_readiness()
    return JSONResponse(status_code=200 if result.get("ready") else 503, content=result)

@app.get("/api/runtime")
async def runtime_info() -> Dict[str, object]:
    in_docker = os.path.exists("/.dockerenv")
    if not in_docker:
        try:
            with open("/proc/1/cgroup", "r", encoding="utf-8", errors="ignore") as fh:
                cg = fh.read()
            in_docker = any(marker in cg for marker in ("docker", "containerd", "kubepods"))
        except Exception:
            in_docker = False
    ollama_url = (
        os.getenv("OLLAMA_BASE_URL")
        or os.getenv("OLLAMA_URL")
        or ("http://host.docker.internal:11434/v1" if in_docker else "http://127.0.0.1:11434/v1")
    )
    return {
        "in_docker": in_docker,
        "ollama_base_url": ollama_url,
    }

# ========= LIFECYCLE =========

@asynccontextmanager
async def _lifespan(app):
    """Modern lifespan context manager replacing deprecated @app.on_event."""
    # ── STARTUP ──
    await _startup_event()
    yield
    # ── SHUTDOWN ──
    await _shutdown_event()

app.router.lifespan_context = _lifespan


async def _startup_event():
    global upload_cleanup_task
    logger.info("Application starting up...")
    try:  # ORW-1247: the deployed world-first state, readable from the journal (a boolean and its source only, never a value)
        from src.settings import world_first_startup_line as _wf_line
        logger.info(_wf_line())
    except Exception:  # failsoft-ok: a log line must never block startup
        pass
    try:  # ORW-1026: the swallowed-failure counts file exists from start, so the doctor's "no file" means the app cannot write it
        from src.failsoft_counter import ensure_file as _failsoft_ensure_file
        _failsoft_ensure_file()
    except Exception:  # failsoft-ok: ensure_file never raises; the import guard keeps start-up alive regardless
        pass
    try:  # ORW-1536: the usage ledger is imported lazily on the first stream; pay that cold import here, not on the event loop
        from src import orwell_token_ledger as _preload_tl  # noqa: F401
    except Exception:  # failsoft-ok: a preload only; the lazy import still works
        pass
    try:  # ORW-1461: log the code that holds the event loop when any stall passes 250 ms
        from src import loop_lag_guard as _llg
        _llg.start()
    except Exception:  # failsoft-ok: observability (the app runs without the guard)
        pass
    try:  # ORW-406: a fresh process has no turn in flight; clear a stale signal left by the last one
        from src.turn_inflight import publish_inflight as _pub_inflight
        _pub_inflight(0)
    except Exception:
        pass
    # Backfill the in-memory LLM I/O ring from its durable archive BEFORE any model call, so the
    # "LLM I/O (live)" status-page view isn't blank after a restart (the ring is per-process; the
    # file persists). Must run pre-traffic so seeded history keeps lower seq than live calls.
    try:
        from src import llm_trace as _llm_trace
        _seeded = _llm_trace.seed_ring_from_file()
        if _seeded:
            logger.info("LLM I/O live ring seeded with %d archived record(s)", _seeded)
    except Exception as _e:
        logger.debug("LLM I/O ring seed skipped: %s", _e)
    # ORW-202: restore the narrator's pacing / re-ground bookkeeping a restart used to drop (empty stores only; fail-soft).
    from src import fe_standby as _fe_standby
    if not _fe_standby.standby_enabled():   # ORW-1475: a standby restores at promotion, after the live front end's last save
        _restore_belt_state()
    # PO ruling 2026-11-02: DeepSeek's own API is the new-install default. A keyed, endpoint-less
    # first boot creates the endpoint from DEEPSEEK_API_KEY (no-op otherwise; never touches existing).
    try:
        from src.deepseek_seed import pin_legacy_model_defaults, seed_deepseek_endpoint_from_env
        pin_legacy_model_defaults()  # existing installs keep their effective models (PR #1935 review)
        seed_deepseek_endpoint_from_env()
        from src.text_routing import migrate_saved_text_settings
        migrate_saved_text_settings()  # ORW-287: game build text is DeepSeek direct; OpenRouter is images only
    except Exception as _e:
        logger.warning("DeepSeek endpoint seed skipped (fail-open): %s", _e)
    webhook_manager.set_loop(asyncio.get_running_loop())
    if _fe_standby.standby_enabled():
        # ORW-1475: a standby front end (the new build, waiting beside the live one) does none of the once-per-system startup work until it is promoted.
        _fe_standby.STATE.standby = True
        app.state._startup_tasks = getattr(app.state, "_startup_tasks", [])
        app.state._fe_promote_task = asyncio.create_task(_fe_standby.watch_promote(_startup_activate))
        logger.info("Application started in STANDBY (waiting for the promote flag %s)", _fe_standby.promote_flag_path())
        return
    await _startup_activate()


def _restore_belt_state():
    try:
        from src import belt_state_persist
        _restored = belt_state_persist.restore()
        if _restored:
            logger.info("belt state restored: %d entr(ies)", _restored)
    except Exception as _e:  # failsoft-ok: a missing/corrupt file must never block startup
        logger.debug("belt-state restore skipped: %s", _e)


def _reload_after_standby():
    """ORW-1475: a promoted standby read these at ITS start, and the front end it replaces has served players since: read them again (a failure fails the promotion, and the old front end keeps serving)."""
    auth_manager._load()
    auth_manager._load_sessions()
    session_manager.sessions.clear()
    session_manager.load_sessions()
    _restore_belt_state()


async def _startup_activate():
    """The startup work that must run in exactly one process: a normal boot runs it at once; a standby front end runs it when it is promoted (ORW-1475)."""
    global upload_cleanup_task
    from src import fe_standby as _fe_standby
    if _fe_standby.STATE.promoted:
        _reload_after_standby()
    # Wipe any leftover incognito sessions from previous process — they're
    # ephemeral by design and must not survive a restart.
    try:
        from core.database import SessionLocal as _SL, Session as _DbSess, ChatMessage as _DbMsg
        _db = _SL()
        try:
            _ghosts = _db.query(_DbSess).filter(_DbSess.name.in_(("Nobody", "Incognito"))).all()
            for _g in _ghosts:
                _db.query(_DbMsg).filter(_DbMsg.session_id == _g.id).delete()
                _db.delete(_g)
            if _ghosts:
                _db.commit()
                logger.info(f"Purged {len(_ghosts)} leftover incognito session(s)")
        finally:
            _db.close()
    except Exception as e:
        logger.debug(f"Incognito purge skipped: {e}")
    # Strong refs to fire-and-forget startup tasks. Without this, Python may
    # GC tasks created with `asyncio.create_task(...)` before they finish.
    _startup_tasks: list[asyncio.Task] = getattr(app.state, "_startup_tasks", [])
    app.state._startup_tasks = _startup_tasks
    if upload_cleanup_func:
        upload_cleanup_task = asyncio.create_task(upload_cleanup_func())
    # ORW-970: pick up season-start steps (house-entry hold, world snapshot, producer persona, habits + culture) that a restart left owed.
    try:
        from src import orwell_season_checklist
        _resume_task = orwell_season_checklist.start_resume_task()
        if _resume_task is not None:
            _startup_tasks.append(_resume_task)
    except Exception as _e:  # failsoft-ok: resume is recovery bookkeeping, never a startup blocker
        logger.warning("season-start checklist resume skipped: %s", _e)
    # ORW-1470: the casting retry list (items whose real step has not yet succeeded; survives a restart) is drained on its own schedule.
    try:
        from src import orwell_retry_policy
        _rp_task = orwell_retry_policy.start_worker()
        if _rp_task is not None:
            _startup_tasks.append(_rp_task)
    except Exception as _e:  # failsoft-ok: a worker that did not start is reported on the next line and never blocks startup
        logger.warning("casting retry worker not started: %s", _e)
    # Always-on monitor that auto-continues the agent when a background bash
    # job (#!bg) finishes — re-invokes the turn with the job output.
    try:
        from src.bg_monitor import start_bg_monitor
        _startup_tasks.append(start_bg_monitor())
    except Exception as _e:
        logger.warning("Failed to start background-job monitor: %s", _e)
    try:  # ORW-1289: the ops-file trigger for the reading-call corpus check (no admin login; the app runs it with its own config)
        from src import reading_corpus_run
        _startup_tasks.append(asyncio.create_task(reading_corpus_run.watch_ops_flag()))
    except Exception as _e:  # failsoft-ok: a diagnostic watcher never blocks startup
        logger.warning("Failed to start the reading-corpus ops watcher: %s", _e)
    try:  # ORW-1249 C.2: the ops-file trigger for the fact judge's measurement (no admin login; the app runs it with its own config)
        from src import one_check_judge_run
        _startup_tasks.append(asyncio.create_task(one_check_judge_run.watch_ops_flag()))
    except Exception as _e:  # failsoft-ok: a diagnostic watcher never blocks startup
        logger.warning("Failed to start the fact-judge ops watcher: %s", _e)
    try:  # ORW-1635: the ops-file trigger for the knowledge paraphrase rule's measurement
        from src import knowledge_paraphrase_run
        _startup_tasks.append(asyncio.create_task(knowledge_paraphrase_run.watch_ops_flag()))
    except Exception as _e:  # failsoft-ok: a diagnostic watcher never blocks startup
        logger.warning("Failed to start the knowledge-paraphrase ops watcher: %s", _e)
    try:  # ORW-1274: the ops-file trigger that classifies the season's replies for the new-facts share
        from src import newfacts_run
        _startup_tasks.append(asyncio.create_task(newfacts_run.watch_ops_flag()))
    except Exception as _e:  # failsoft-ok: a diagnostic watcher never blocks startup
        logger.warning("Failed to start the new-facts ops watcher: %s", _e)
    try:  # ORW-1530: the ops-file trigger for the speech-clock rule's measurement
        from src import one_check_speech_run
        _startup_tasks.append(asyncio.create_task(one_check_speech_run.watch_ops_flag()))
    except Exception as _e:  # failsoft-ok: a diagnostic watcher never blocks startup
        logger.warning("Failed to start the speech-clock ops watcher: %s", _e)
    try:  # ORW-1531: the ops-file trigger for the canon judge's measurement
        from src import one_check_canon_run
        _startup_tasks.append(asyncio.create_task(one_check_canon_run.watch_ops_flag()))
    except Exception as _e:  # failsoft-ok: a diagnostic watcher never blocks startup
        logger.warning("Failed to start the canon-judge ops watcher: %s", _e)
    try:  # ORW-1531: the ops-file trigger for the one check's rewrite probe (real narrator calls, counts only)
        from src import one_check_rewrite_probe
        _startup_tasks.append(asyncio.create_task(one_check_rewrite_probe.watch_ops_flag()))
    except Exception as _e:  # failsoft-ok: a diagnostic watcher never blocks startup
        logger.warning("Failed to start the rewrite-probe ops watcher: %s", _e)
    try:  # ORW-1019: the hourly read-only provider balance check (warns under the configured line)
        from src import orwell_provider_balance
        _startup_tasks.append(asyncio.create_task(orwell_provider_balance.run_forever()))
    except Exception as _e:  # failsoft-ok: a balance check never blocks startup
        logger.warning("Failed to start the provider balance check: %s", _e)
    # MCP servers can be slow or blocked by local tooling. Connect them after
    # the web server is accepting traffic instead of delaying the whole UI.
    async def _startup_mcp_connections():
        try:
            from src.builtin_mcp import register_builtin_servers
            await register_builtin_servers(mcp_manager)
        except BaseException as e:
            logger.warning(f"Built-in MCP registration failed (non-critical): {type(e).__name__}: {e}")
        try:
            await asyncio.wait_for(mcp_manager.connect_all_enabled(), timeout=20)
        except asyncio.TimeoutError:
            logger.warning("User MCP startup timed out (non-critical)")
        except BaseException as e:
            logger.warning(f"MCP startup failed (non-critical): {type(e).__name__}: {e}")

    _startup_tasks.append(asyncio.create_task(_startup_mcp_connections()))

    # ORW-406 primed the engine-state read cache here. Removed (review of #2720): the read carried no
    # user, so it hit the anonymous cache bucket nobody reads, expired in 400 ms anyway, and failed with
    # "missing user identity" on every restart. The first real poll warms its own per-user entry.

    # Pre-warm the RAG tool index off the request path. Loading the local
    # embedding model + opening ChromaDB + indexing the built-in tools is a
    # one-time ~1-3s cost that otherwise lands on the user's FIRST message
    # (showing up as a big `tool_selection` time). Doing it here makes the
    # first turn as fast as subsequent ones (warm embed ≈ a few ms).
    async def _warmup_tool_index():
        try:
            from src.tool_index import get_tool_index
            idx = await asyncio.to_thread(get_tool_index)
            if idx:
                await asyncio.to_thread(idx.get_tools_for_query, "warmup", 8)
                logger.info("[startup] Tool index pre-warmed")
        except Exception as e:
            logger.warning(f"Tool index warmup failed (non-critical): {type(e).__name__}: {e}")

    # The RAG ToolIndex (ChromaDB-backed dynamic tool selection) is an inherited
    # workspace subsystem. Orwell uses its own fixed permissioned allowlist + the
    # keyword-fallback selection in agent_loop, so the game build never wires it.
    # Skip the warmup entirely (no construction attempt) unless ChromaDB is
    # explicitly configured. The full workspace (ORWELL_GAME_BUILD=0) keeps it.
    def _toolindex_warmup_wanted() -> bool:
        try:
            from src.tool_index import _toolindex_wanted
            return _toolindex_wanted()
        except Exception:
            return True
    if _toolindex_warmup_wanted():
        _startup_tasks.append(asyncio.create_task(_warmup_tool_index()))
    else:
        logger.info(
            "Game build: RAG ToolIndex not wired (fixed permissioned allowlist + "
            "keyword-fallback tool selection; set CHROMADB_HOST to enable RAG). "
            "Startup summary: vector document RAG off and python-magic fallback are expected here; "
            "their detail lines are DEBUG or once-per-process INFO, so any WARNING in a clean start is real."
        )
    # Warmup: ping all known LLM endpoints to prime connections
    async def _warmup_endpoints():
        try:
            import httpx
            endpoints = model_discovery.get_endpoints() if model_discovery else []
            for ep in endpoints[:5]:
                url = ep.get("url", "").replace("/chat/completions", "/models")
                if url:
                    try:
                        async with httpx.AsyncClient(timeout=5.0) as client:
                            await client.get(url)
                        logger.info(f"Warmup ping OK: {url}")
                    except Exception as e:
                        logger.debug(f"Warmup ping failed for endpoint: {e}")
        except Exception as e:
            logger.debug(f"Warmup ping skipped: {e}")

    _startup_tasks.append(asyncio.create_task(_warmup_endpoints()))

    # ADR 0006: re-apply the persisted in-game-clock setting to the engine on boot (the engine's runtime
    # override resets on restart). Best-effort, fail-soft; never blocks startup.
    async def _apply_time_of_day():
        # Multiuser: a userless boot apply is REFUSED by the engine (setTimeOfDay is a process-global
        # flag with no sandbox to route through at boot, and it is not a sandbox-creating tool, so an
        # unknown/absent user is rejected). Defer to the FE's first-framed-turn lazy apply
        # (chat_helpers._apply_persisted_time_of_day_once), which runs once a real user's sandbox
        # exists. Single-tenant: the userless call routes to the "default" sandbox and works here.
        if os.getenv("ORWELL_ENGINE_MULTIUSER"):
            logger.info("Time-of-day boot apply deferred to first user turn (multiuser mode)")
            return
        try:
            from src.settings import load_settings
            from src import orwell_engine
            enabled = bool(load_settings().get("time_of_day_enabled", True))
            # #1320: emit a greppable, bundle-verifiable confirmation of what the in-game clock (and the
            # HOH→nominations night gating that rides it) was set to at boot. A non-raising call means the
            # engine accepted setTimeOfDay; a pre-game "no active game" miss falls through to the deferred
            # framed-turn apply (which logs its own APPLIED line once a sandbox exists).
            ack = await orwell_engine.set_time_of_day(enabled)
            logger.info(
                "Time-of-day APPLIED to engine on boot: enabled=%s (night gating %s)%s",
                enabled, "ON" if enabled else "OFF", "" if ack else " (no ack — deferred apply will retry)",
            )
        except Exception as _e:
            # Pre-game this is EXPECTED ("no active game for this user") — the apply re-runs at the
            # two in-game seams (the framed-turn lazy apply + the new-game route, M1-2/audit A2),
            # so an expected miss logs as info, and only a genuinely unexpected failure warns.
            if "no active game" in str(_e).lower():
                logger.info("Time-of-day boot apply deferred (no game yet — applied at first framed turn/new-game): %s", _e)
            else:
                logger.warning("Failed to apply time-of-day setting on boot: %s", _e)
    _startup_tasks.append(asyncio.create_task(_apply_time_of_day()))

    # Keep-alive: ping endpoints every 60 seconds to prevent cold starts
    async def _keepalive_loop():
        while True:
            try:
                await asyncio.sleep(60)
                await _warmup_endpoints()
            except Exception as e:
                logger.warning(f"Keepalive loop error: {e}")
                await asyncio.sleep(300)  # Back off on error

    _startup_tasks.append(asyncio.create_task(_keepalive_loop()))

    async def _ensure_default_tasks():
        # Create/reconcile default automation tasks + personal assistant for every user.
        owners = set()
        try:
            import json as _json
            auth_path = "data/auth.json"
            with open(auth_path, encoding="utf-8") as f:
                users = _json.load(f).get("users", {})
            owners.update(users.keys())
        except Exception as e:
            logger.debug(f"Default task auth-owner scan: {e}")

        # Also reconcile owners already present in scheduled_tasks. This cleans
        # up stale/demo/deleted-user built-ins that are no longer in auth.json;
        # otherwise their old scheduled rows can keep firing forever.
        try:
            from core.database import SessionLocal, ScheduledTask
            from src.task_scheduler import HOUSEKEEPING_DEFAULTS
            builtin_names = []
            for defs in HOUSEKEEPING_DEFAULTS.values():
                builtin_names.append(defs["name"])
                builtin_names.extend(defs.get("legacy_names") or [])
            db_seed = SessionLocal()
            try:
                rows = db_seed.query(ScheduledTask.owner).filter(
                    (ScheduledTask.action.in_(list(HOUSEKEEPING_DEFAULTS.keys())))
                    | (ScheduledTask.name.in_(builtin_names))
                ).distinct().all()
                owners.update(row[0] for row in rows if row[0])
            finally:
                db_seed.close()
        except Exception as e:
            logger.debug(f"Default task existing-owner scan: {e}")

        try:
            for uname in sorted(owners):
                try:
                    await task_scheduler.ensure_defaults(uname)
                except Exception as e:
                    logger.debug(f"ensure_defaults({uname}): {e}")
        except Exception as e:
            logger.debug(f"Default tasks: {e}")

    # Reconcile built-in tasks before the runner starts. Otherwise legacy
    # scheduled built-ins can fire once before being converted to event tasks.
    await _ensure_default_tasks()

    # Disk-backed skills are not covered by the DB legacy-owner sweep. Repair
    # ownerless or deleted/test-owner SKILL.md files so strict owner filtering
    # does not make an existing library look empty after auth/account changes.
    try:
        import json as _json
        auth_path = "data/auth.json"
        with open(auth_path, encoding="utf-8") as f:
            users = _json.load(f).get("users", {})
        primary_owner = None
        for uname, udata in users.items():
            if udata.get("is_admin") is True:
                primary_owner = uname
                break
        if not primary_owner and users:
            primary_owner = next(iter(users))
        if primary_owner:
            changed = skills_manager.backfill_owner(primary_owner, set(users.keys()))
            if changed:
                logger.info("Assigned %s legacy skill file(s) to %s", changed, primary_owner)
    except Exception as e:
        logger.debug(f"Skill owner backfill skipped: {e}")

    # Start scheduled task runner — skip when running under a cron-driven
    # deployment where an external worker drives task firing. Mirrors
    # `ORWELL_INPROCESS_POLLERS` from the email pollers.
    _tasks_inprocess = os.environ.get("ORWELL_INPROCESS_TASKS", "1").strip().lower()
    if _tasks_inprocess not in ("0", "false", "no", "off", ""):
        await task_scheduler.start()
    else:
        logger.info(
            "In-process task scheduler disabled (ORWELL_INPROCESS_TASKS=0); "
            "drive task firing externally (e.g. cron)."
        )
    # Periodic null-owner sweep — re-runs the legacy-owner assignment hourly
    # so any data created while auth was disabled / localhost-bypassed gets
    # claimed by the admin instead of staying world-visible (M19).
    async def _null_owner_sweep_loop():
        while True:
            try:
                await asyncio.sleep(3600)
                from core.database import _migrate_assign_legacy_owner
                await asyncio.to_thread(_migrate_assign_legacy_owner)
            except Exception as e:
                logger.debug(f"Null-owner sweep skipped: {e}")
                await asyncio.sleep(3600)

    _startup_tasks.append(asyncio.create_task(_null_owner_sweep_loop()))

    # Nightly skill audit — at ~02:00 local, test + judge a batch of the
    # least-recently-checked skills, auto-fixing/escalating weak ones (never
    # deletes). Rotates through the library so each night covers different
    # skills. Gated by the `skill_audit_nightly` setting (default on); hour via
    # `skill_audit_hour` (default 2), batch size via `skill_audit_batch` (8).
    async def _skill_audit_nightly_loop():
        from datetime import timedelta
        while True:
            try:
                from src.settings import get_setting
                hour = int(get_setting("skill_audit_hour", 2) or 2)
            except Exception:
                hour = 2
            now = datetime.now()
            nxt = now.replace(hour=hour % 24, minute=0, second=0, microsecond=0)
            if nxt <= now:
                nxt += timedelta(days=1)
            await asyncio.sleep(max(60, (nxt - now).total_seconds()))
            try:
                from src.settings import get_setting
                if not get_setting("skill_audit_nightly", True):
                    continue
                batch = int(get_setting("skill_audit_batch", 8) or 8)
                from routes.skills_routes import run_scheduled_skill_audit
                await run_scheduled_skill_audit(skills_manager, owner=None, max_skills=batch)
            except Exception as e:
                logger.warning(f"Nightly skill audit failed: {e}")

    # ORW-169: the game build has no skills library, and the nightly audit spends model calls judging skills nobody can use - not started there.
    from src.settings import game_build_enabled as _gb_enabled
    if not _gb_enabled():
        _startup_tasks.append(asyncio.create_task(_skill_audit_nightly_loop()))

    # Cookbook serve lifecycle — kills scheduler-launched serves whose
    # window-end has passed. Paired with the cookbook_serve builtin
    # action; both are no-ops unless a scheduled task actually launches
    # something with end_after_min set. Removing this line + the
    # cookbook_serve entry in BUILTIN_ACTIONS + src/cookbook_serve_lifecycle.py
    # removes the feature.
    # ORW-169: the cookbook (local model serving) is a dropped vertical in the game build - its lifecycle sweeper is not started there.
    if not _gb_enabled():
        from src.cookbook_serve_lifecycle import cookbook_serve_lifecycle_loop
        _startup_tasks.append(asyncio.create_task(cookbook_serve_lifecycle_loop()))

    # G20: the portrait reconciler — one background task per process that verifies the
    # active cast's portrait set is complete and retries the gap through the standard
    # pipeline (per-houseguest budgeted backoff; provider absence idles without consuming
    # the budget). It sweeps only users seen by the roster/portrait routes, so it idles
    # until someone actually plays. ensure_reconciler_started keeps its own strong ref
    # and is idempotent (the single-task guard).
    try:
        from src import orwell_portraits as _orwell_portraits
        _orwell_portraits.ensure_reconciler_started()
    except Exception as e:
        logger.warning(f"Portrait reconciler not started (non-critical): {e}")

    # ORW-369: the running-season portrait upgrader — one quiet background task that re-shoots
    # old-wording faces one houseguest at a time (idempotent; sweeps only users already seen).
    try:
        from src import orwell_portrait_upgrade as _orwell_portrait_upgrade
        _orwell_portrait_upgrade.ensure_upgrader_started()
    except Exception as e:
        logger.warning(f"Portrait upgrader not started (non-critical): {e}")

    logger.info("Application startup complete")

async def _shutdown_event():
    logger.info("Application shutting down...")
    try:
        from src import loop_lag_guard as _llg_stop
        _llg_stop.stop()
    except Exception:  # failsoft-ok: observability
        pass
    try:  # ORW-1355: running turns and their after-reply work get a bounded grace (not cancelled at once), so the stop never stores a half-processed turn
        from src import turn_inflight as _ti_stop
        _left = await _ti_stop.wait_idle(_ti_stop.shutdown_grace_s())
        if _left:
            logger.warning("shutdown grace over with %d turn(s)/task(s) still running", _left)
    except Exception:  # failsoft-ok: the stop must always proceed
        pass
    try:  # ORW-954: flush the pacing counters (the entrance cadence) now - the debounced turn-end save may still be waiting on its timer
        from src import belt_state_persist as _bsp_shutdown
        _bsp_shutdown.save_now()
    except Exception:  # failsoft-ok: best-effort durability
        pass
    _promote_task = getattr(app.state, "_fe_promote_task", None)   # ORW-1475: a standby that was never promoted stops waiting
    if _promote_task is not None and not _promote_task.done():
        _promote_task.cancel()
    try:  # ORW-1508: write any retry-list snapshot still pending on the writer thread. uvicorn re-raises SIGTERM after its graceful shutdown with the
        # default handler back in place, so the process dies by the signal and atexit never runs; this hook is the flush the service's stop gets.
        from src import orwell_retry_policy as _rp_shutdown
        await asyncio.to_thread(_rp_shutdown.flush)
    except Exception:  # failsoft-ok: best-effort durability
        pass
    try:  # ORW-1598: and the portrait attempt lines still waiting for their writer thread
        from src import orwell_portraits as _pt_shutdown
        await asyncio.to_thread(_pt_shutdown.flush_attempt_log)
    except Exception:  # failsoft-ok: best-effort durability
        pass
    if upload_cleanup_task:
        upload_cleanup_task.cancel()
        try:
            await upload_cleanup_task
        except asyncio.CancelledError:
            pass
    # Stop task scheduler (no-op if it never started under the gate)
    try:
        await task_scheduler.stop()
    except Exception:
        pass
    # Close webhook manager
    try:
        await webhook_manager.close()
    except Exception as e:
        logger.warning(f"Webhook manager shutdown error: {e}")
    # Disconnect all MCP servers
    try:
        await mcp_manager.disconnect_all()
    except Exception as e:
        logger.warning(f"MCP shutdown error: {e}")
    logger.info("Application shutdown complete")
