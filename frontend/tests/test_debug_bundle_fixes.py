"""Targeted gates for the 2026-06-23 debug-bundle fixes.

Covers:
  • #581 — the session TTL is tightened (24h default) and ORWELL_SESSION_TTL_HOURS-configurable.
  • #546 — _resolve_llm_fn refuses an image-only model for JSON authoring (fail-soft).
  • #559 — the gateway-wide webhook secret is fail-closed when configured.
  • #560 — the gateway turn path is rate-limited and honors the per-user daily cap.
  • Producer's Vault opt-in (mandate #2) — the debug bundle is Vault-free BY DEFAULT and
    includes the live Producer's Vault ONLY behind the explicit ?vault=1 admin opt-in.

Roles only; no houseguest/player names.
"""

import importlib
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


# ── #581: session TTL ─────────────────────────────────────────────────────────

def test_session_ttl_defaults_to_24h(monkeypatch):
    monkeypatch.delenv("ORWELL_SESSION_TTL_HOURS", raising=False)
    auth = importlib.reload(importlib.import_module("core.auth"))
    assert auth._token_ttl_seconds() == 24 * 60 * 60
    # Default is well below the old 7-day window.
    assert auth._token_ttl_seconds() < 7 * 24 * 60 * 60


def test_session_ttl_is_configurable(monkeypatch):
    monkeypatch.setenv("ORWELL_SESSION_TTL_HOURS", "48")
    auth = importlib.reload(importlib.import_module("core.auth"))
    assert auth._token_ttl_seconds() == 48 * 60 * 60


def test_session_ttl_clamps_garbage_to_default(monkeypatch):
    auth = importlib.import_module("core.auth")
    for bad in ("not-a-number", "0", "100000"):  # below 1h / above 30d / non-numeric
        monkeypatch.setenv("ORWELL_SESSION_TTL_HOURS", bad)
        assert auth._token_ttl_seconds() == 24 * 60 * 60


# ── #546: image-only utility model guard ──────────────────────────────────────

def test_resolve_llm_fn_skips_image_only_model(monkeypatch):
    cast = importlib.import_module("src.orwell_cast_authoring")
    resolver = importlib.import_module("src.endpoint_resolver")

    # The only resolvable utility model is an image model.
    monkeypatch.setattr(resolver, "resolve_endpoint",
                        lambda kind, owner=None: ("http://x/v1", "flux-1.1-pro", {}))
    monkeypatch.setattr(resolver, "resolve_utility_fallback_candidates",
                        lambda owner=None: [])

    import asyncio
    fn = asyncio.get_event_loop().run_until_complete(cast._resolve_llm_fn("u"))
    # Fail-soft: no text/chat model ⇒ None ⇒ the engine deterministic floor stands.
    assert fn is None


def test_resolve_llm_fn_keeps_text_model(monkeypatch):
    cast = importlib.import_module("src.orwell_cast_authoring")
    resolver = importlib.import_module("src.endpoint_resolver")
    monkeypatch.setattr(resolver, "resolve_endpoint",
                        lambda kind, owner=None: ("http://x/v1", "some-chat-model-v4", {}))
    monkeypatch.setattr(resolver, "resolve_utility_fallback_candidates",
                        lambda owner=None: [])

    import asyncio
    fn = asyncio.get_event_loop().run_until_complete(cast._resolve_llm_fn("u"))
    assert callable(fn)


# ── #559: gateway-wide webhook secret (fail-closed when configured) ───────────

def test_gateway_secret_dormant_when_unset(monkeypatch):
    gr = importlib.import_module("routes.gateway_routes")
    monkeypatch.delenv("ORWELL_GATEWAY_WEBHOOK_SECRET", raising=False)
    assert gr._gateway_secret_ok({}) is True  # no secret ⇒ unchanged


def test_gateway_secret_required_when_configured(monkeypatch):
    gr = importlib.import_module("routes.gateway_routes")
    monkeypatch.setenv("ORWELL_GATEWAY_WEBHOOK_SECRET", "s3cr3t")
    # Missing header ⇒ reject (fail-closed).
    assert gr._gateway_secret_ok({}) is False
    # Wrong header ⇒ reject.
    assert gr._gateway_secret_ok({"X-Orwell-Gateway-Secret": "nope"}) is False
    # Correct header ⇒ allow.
    assert gr._gateway_secret_ok({"X-Orwell-Gateway-Secret": "s3cr3t"}) is True


# ── #560: gateway turn-path rate limit + per-user daily cap ───────────────────

def test_gateway_rate_limit_trips_after_max(monkeypatch):
    tl = importlib.import_module("gateway.turn_limits")
    tl.reset_for_tests()
    monkeypatch.setattr(tl, "RATE_MAX", 3)
    monkeypatch.setattr(tl, "RATE_WINDOW_S", 60.0)
    ident = "telegram:rate-test"
    assert [tl.is_rate_limited(ident) for _ in range(3)] == [False, False, False]
    assert tl.is_rate_limited(ident) is True  # the 4th in-window turn is limited
    tl.reset_for_tests()


def test_gateway_daily_cap_honors_privilege(monkeypatch):
    tl = importlib.import_module("gateway.turn_limits")
    tl.reset_for_tests()

    class _Auth:
        def __init__(self, cap):
            self._cap = cap

        def get_privileges(self, user):
            return {"max_messages_per_day": self._cap}

    # cap of 2: first two allowed, the third is capped.
    auth = _Auth(2)
    assert tl.daily_cap_exceeded("u", auth) is False
    assert tl.daily_cap_exceeded("u", auth) is False
    assert tl.daily_cap_exceeded("u", auth) is True
    tl.reset_for_tests()


def test_gateway_daily_cap_zero_is_uncapped(monkeypatch):
    tl = importlib.import_module("gateway.turn_limits")
    tl.reset_for_tests()

    class _Auth:
        def get_privileges(self, user):
            return {"max_messages_per_day": 0}

    auth = _Auth()
    assert all(tl.daily_cap_exceeded("admin", auth) is False for _ in range(50))
    tl.reset_for_tests()


def test_gateway_daily_cap_fail_open_without_auth():
    tl = importlib.import_module("gateway.turn_limits")
    assert tl.daily_cap_exceeded("u", None) is False
    assert tl.daily_cap_exceeded("", object()) is False


# ── Producer's Vault opt-in in the debug bundle (mandate #2) ──────────────────
#
# THE GATE (the Vault Wall, opt-in form): the downloadable debug bundle stays
# Vault-free BY DEFAULT (byte-identically, as before this change) and may include
# the live Producer's Vault ONLY behind the explicit ?vault=1 admin opt-in. The
# opt-in must be admin-only and unreachable on any non-admin/player path. We plant
# a recognizable Vault sentinel into the sanctioned producerVault unseal and prove:
#   1. the DEFAULT bundle (no param) has NO Vault content (no section, sentinel absent);
#   2. the ?vault=1 bundle (admin) DOES carry the Vault section (sentinel present);
#   3. a non-admin cannot obtain the vault bundle (the admin gate holds, no leak).

ahr = importlib.import_module("routes.admin_health_routes")
orwell_engine = importlib.import_module("src.orwell_engine")

# A recognizable off-screen secret — the kind of content that lives ONLY in the Vault.
_VAULT_SENTINEL = "OFFSCREEN-VAULT-SENTINEL-do-not-leak"

# SEC-4: the Vault-reveal path requires a GENUINE admin channel, not the AUTH_ENABLED=false
# bypass. ORW-179: every unit app below carries a REAL admin fixture (a real AuthManager and the
# app's cookie-session step, tests/_admin_session.py), and _ADMIN_HDRS is that admin's session
# cookie, so the tests exercise the real reveal path through a real admin. Any request WITHOUT it
# under auth-off must be refused (the closed hole). The retired loopback token opens nothing.
import tempfile
from pathlib import Path

from _admin_session import SESSION_COOKIE, install_session_auth

_ADMIN_HDRS: dict = {}     # refreshed by every _vault_app(): {"Cookie": "<the admin's session>"}
_PLAYER_HDRS: dict = {}    # the same app's logged-in NON-admin session


def _vault_app():
    app = FastAPI()
    app.include_router(ahr.setup_admin_health_routes())
    app.include_router(ahr.setup_admin_status_page())
    admin, player = install_session_auth(app, Path(tempfile.mkdtemp(prefix="orw179-auth-")))
    _ADMIN_HDRS.clear()
    _ADMIN_HDRS["Cookie"] = f"{SESSION_COOKIE}={admin[SESSION_COOKIE]}"
    _PLAYER_HDRS.clear()
    _PLAYER_HDRS["Cookie"] = f"{SESSION_COOKIE}={player[SESSION_COOKIE]}"
    return app


@pytest.fixture
def quiet_bundle(monkeypatch):
    """Make the bundle assemble cheaply + deterministically without a live engine,
    AND plant the Vault sentinel into the sanctioned producerVault unseal."""
    async def fake_snapshot(user):
        return {"generatedAt": "2026-06-25T00:00:00+00:00", "engine": {"ok": True}}

    async def fake_extras(user):
        return {}

    async def fake_producer_vault(user=None):
        # The shape the status-page renderer expects, carrying the sentinel as hidden content.
        return {"winner": None,
                "hiddenStory": [{"type": "scheme", "content": _VAULT_SENTINEL}],
                "twists": [], "evictionVotes": []}

    monkeypatch.setattr(ahr, "_health_snapshot", fake_snapshot)
    monkeypatch.setattr(ahr, "_bundle_extras", fake_extras)
    monkeypatch.setattr(orwell_engine, "producer_vault", fake_producer_vault)


def test_debug_bundle_default_is_vault_free(monkeypatch, quiet_bundle):
    # (1) DEFAULT bundle (no param) — Vault-free: no section, sentinel absent.
    monkeypatch.setenv("AUTH_ENABLED", "false")  # admin posture (gate bypassed)
    client = TestClient(_vault_app(), raise_server_exceptions=False, client=("127.0.0.1", 50000))
    r = client.get("/api/admin/debug-bundle")
    assert r.status_code == 200
    assert _VAULT_SENTINEL not in r.text, "the Vault leaked into the DEFAULT bundle"
    bundle = json.loads(r.content)
    assert "producerVault" not in bundle
    assert "_SPOILERS" not in bundle


def test_debug_bundle_vault_optin_includes_the_vault(monkeypatch, quiet_bundle):
    # (2) ?vault=1 (authenticated admin) — the Vault section is present, sentinel included, marked.
    # SEC-4: the reveal now requires a genuine admin channel even under auth-off; the loopback
    # internal-tool token is the authenticated-admin stand-in in this middleware-less unit app.
    monkeypatch.setenv("AUTH_ENABLED", "false")
    client = TestClient(_vault_app(), raise_server_exceptions=False, client=("127.0.0.1", 50000))
    r = client.get("/api/admin/debug-bundle?vault=1", headers=_ADMIN_HDRS)
    assert r.status_code == 200
    assert _VAULT_SENTINEL in r.text, "the opt-in bundle must carry the unsealed Vault"
    bundle = json.loads(r.content)
    assert "producerVault" in bundle
    # the section is clearly labelled as spoiler content
    assert "_SPOILERS" in bundle and "Producer's Vault" in bundle["_SPOILERS"]
    # the sentinel rides inside the producerVault section specifically
    assert _VAULT_SENTINEL in json.dumps(bundle["producerVault"])


def test_debug_bundle_vault_optin_alias(monkeypatch, quiet_bundle):
    # The documented alias ?include_vault=1 behaves identically to ?vault=1.
    monkeypatch.setenv("AUTH_ENABLED", "false")
    client = TestClient(_vault_app(), raise_server_exceptions=False, client=("127.0.0.1", 50000))
    r = client.get("/api/admin/debug-bundle?include_vault=1", headers=_ADMIN_HDRS)
    assert r.status_code == 200
    bundle = json.loads(r.content)
    assert "producerVault" in bundle and _VAULT_SENTINEL in r.text


def test_debug_bundle_vault_optin_is_admin_gated(monkeypatch, quiet_bundle):
    # (3) A non-admin cannot obtain the vault bundle — the admin gate holds, nothing leaks.
    monkeypatch.setenv("AUTH_ENABLED", "true")  # default posture, no admin session
    client = TestClient(_vault_app(), raise_server_exceptions=False, client=("127.0.0.1", 50000))
    r = client.get("/api/admin/debug-bundle?vault=1")
    assert r.status_code == 403
    assert _VAULT_SENTINEL not in r.text  # refused BEFORE any Vault content is assembled


def test_debug_bundle_vault_optin_zero_auth_refused_under_auth_off(monkeypatch, quiet_bundle):
    # SEC-4 (the closed hole): AUTH_ENABLED=false must NOT let an UNAUTHENTICATED caller dump the
    # Vault via ?vault=1. Before the fix this returned 200 with the sentinel (a mandate #2 breach
    # on any network-exposed auth-off box). The Vault reveal must be an authenticated admin channel
    # regardless of AUTH_ENABLED, so with no admin credential it is refused — nothing leaks.
    monkeypatch.setenv("AUTH_ENABLED", "false")
    client = TestClient(_vault_app(), raise_server_exceptions=False, client=("127.0.0.1", 50000))
    r = client.get("/api/admin/debug-bundle?vault=1")  # NO admin/loopback credential
    assert r.status_code == 403
    assert _VAULT_SENTINEL not in r.text  # refused BEFORE any Vault content is assembled
    # The default (Vault-free) bundle is UNCHANGED under auth-off — it still assembles at 200.
    r2 = client.get("/api/admin/debug-bundle")
    assert r2.status_code == 200
    assert _VAULT_SENTINEL not in r2.text


def test_ops_producer_vault_zero_auth_refused_under_auth_off(monkeypatch, quiet_bundle):
    # SEC-4: the sibling status-page "Unseal" endpoint gets the SAME strict gate.
    monkeypatch.setenv("AUTH_ENABLED", "false")
    client = TestClient(_vault_app(), raise_server_exceptions=False, client=("127.0.0.1", 50000))
    r = client.post("/api/admin/ops/producer-vault")  # unauthenticated
    assert r.status_code == 403
    assert _VAULT_SENTINEL not in r.text
    # With a real admin session the legitimate reveal still works.
    r2 = client.post("/api/admin/ops/producer-vault", headers=_ADMIN_HDRS)
    assert r2.status_code == 200
    assert _VAULT_SENTINEL in r2.text


@pytest.mark.parametrize("auth", ["true", "false"])
def test_orw179_vault_unseal_refuses_a_player_session_and_the_retired_token_header(monkeypatch, quiet_bundle, auth):
    # ORW-179: a logged-in non-admin, and the retired loopback headers sent from loopback, unseal nothing.
    monkeypatch.setenv("AUTH_ENABLED", auth)
    client = TestClient(_vault_app(), raise_server_exceptions=False, client=("127.0.0.1", 50000))
    forged = {"X-Orwell-Internal-Token": "anything", "X-Orwell-Owner": "probe-admin"}
    for hdrs in (_PLAYER_HDRS, forged):
        for r in (client.get("/api/admin/debug-bundle?vault=1", headers=hdrs),
                  client.post("/api/admin/ops/producer-vault", headers=hdrs)):
            assert r.status_code == 403 and _VAULT_SENTINEL not in r.text


def test_debug_bundle_vault_optin_fail_soft(monkeypatch):
    # The opt-in is fail-soft like the rest of the bundle: a broken unseal degrades to an
    # {"error": ...} section, never a 500 — the bundle still assembles and downloads.
    monkeypatch.setenv("AUTH_ENABLED", "false")

    async def fake_snapshot(user):
        return {"generatedAt": "2026-06-25T00:00:00+00:00", "engine": {"ok": True}}

    async def fake_extras(user):
        return {}

    async def boom(user=None):
        raise RuntimeError("engine unreachable")

    monkeypatch.setattr(ahr, "_health_snapshot", fake_snapshot)
    monkeypatch.setattr(ahr, "_bundle_extras", fake_extras)
    monkeypatch.setattr(orwell_engine, "producer_vault", boom)

    client = TestClient(_vault_app(), raise_server_exceptions=False, client=("127.0.0.1", 50000))
    r = client.get("/api/admin/debug-bundle?vault=1", headers=_ADMIN_HDRS)
    assert r.status_code == 200  # never a 500 — the bundle is the operator's last resort
    bundle = json.loads(r.content)
    assert "error" in bundle["producerVault"]


# ── The two-export ruling (owner, 2026-07-13): ONE assembler, flavors differ ONLY in ──
# ── the Vault; the unsealed file is self-identifying; redaction applies to BOTH.      ──


def test_unsealed_export_is_self_identifying(monkeypatch, quiet_bundle):
    """The unsealed export announces itself: `bundle: orwell-debug-unsealed`, the
    _SPOILERS banner, a meta.sections producerVault row marked present/unsealed, and an
    `unsealed` filename — so a casually-shared file can never masquerade as Vault-free."""
    monkeypatch.setenv("AUTH_ENABLED", "false")
    client = TestClient(_vault_app(), raise_server_exceptions=False, client=("127.0.0.1", 50000))
    r = client.get("/api/admin/debug-bundle?vault=1", headers=_ADMIN_HDRS)
    assert r.status_code == 200
    bundle = json.loads(r.content)
    assert bundle["bundle"] == "orwell-debug-unsealed"
    assert "_SPOILERS" in bundle
    assert bundle["meta"]["sections"]["producerVault"]["present"] is True
    assert "orwell-debug-bundle-unsealed-" in r.headers.get("content-disposition", "")
    # …while the STANDARD export keeps the plain name + a closed producerVault row.
    r2 = client.get("/api/admin/debug-bundle")
    b2 = json.loads(r2.content)
    assert b2["bundle"] == "orwell-debug"
    assert b2["meta"]["sections"]["producerVault"]["present"] is False
    assert "unsealed" not in r2.headers.get("content-disposition", "")


def test_standard_and_unsealed_exports_differ_only_in_the_vault(monkeypatch, quiet_bundle):
    """(c) PARITY — one assembler, no drift: the two flavors carry the IDENTICAL non-Vault
    section set; the unsealed export adds EXACTLY {_SPOILERS, producerVault} (and flips
    the self-identifying `bundle` name + the meta producerVault row)."""
    monkeypatch.setenv("AUTH_ENABLED", "false")
    client = TestClient(_vault_app(), raise_server_exceptions=False, client=("127.0.0.1", 50000))
    standard = json.loads(client.get("/api/admin/debug-bundle").content)
    unsealed = json.loads(
        client.get("/api/admin/debug-bundle?vault=1", headers=_ADMIN_HDRS).content)
    assert set(unsealed) - set(standard) == {"_SPOILERS", "producerVault"}
    assert set(standard) - set(unsealed) == set()
    # The same section ROWS exist in both meta indexes (no drift between flavors).
    assert set(standard["meta"]["sections"]) == set(unsealed["meta"]["sections"])
    # Every shared non-Vault section carries the same schema/shape in both flavors.
    assert standard["schema"] == unsealed["schema"] == 3
    for key in set(standard) - {"bundle", "generatedAt", "meta"}:
        assert type(standard[key]) is type(unsealed[key]), f"flavor drift in section: {key}"


def test_standard_export_never_touches_the_vault(monkeypatch, quiet_bundle):
    """(b, structural) The STANDARD export must never even CALL the sanctioned unseal —
    the Vault-free guarantee is structural, not a matter of what happened to serialize."""
    monkeypatch.setenv("AUTH_ENABLED", "false")
    calls = {"n": 0}

    async def counting_producer_vault(user=None):
        calls["n"] += 1
        return {"hiddenStory": [{"type": "scheme", "content": _VAULT_SENTINEL}]}

    import importlib as _il
    _oe = _il.import_module("src.orwell_engine")
    monkeypatch.setattr(_oe, "producer_vault", counting_producer_vault)
    client = TestClient(_vault_app(), raise_server_exceptions=False, client=("127.0.0.1", 50000))
    r = client.get("/api/admin/debug-bundle")
    assert r.status_code == 200
    assert calls["n"] == 0, "the standard export must never invoke the producerVault unseal"
    assert _VAULT_SENTINEL not in r.text
    # The unsealed export invokes it exactly once.
    r2 = client.get("/api/admin/debug-bundle?vault=1", headers=_ADMIN_HDRS)
    assert r2.status_code == 200 and calls["n"] == 1
    assert _VAULT_SENTINEL in r2.text


def test_unsealed_export_still_redacts_credentials(monkeypatch, quiet_bundle):
    """Vault ≠ credentials: the unsealed export reveals GAME secrets, but a seeded api-key
    shape (e.g. pasted into an ops log line that rides a section) is still scrubbed."""
    monkeypatch.setenv("AUTH_ENABLED", "false")
    secret = "sk-UNSEALED-EXPORT-SEEDED-0123456789"
    import logging
    logging.getLogger("unsealed-redaction-test").warning("leaked credential %s", secret)
    client = TestClient(_vault_app(), raise_server_exceptions=False, client=("127.0.0.1", 50000))
    r = client.get("/api/admin/debug-bundle?vault=1", headers=_ADMIN_HDRS)
    assert r.status_code == 200
    assert _VAULT_SENTINEL in r.text            # the Vault content IS revealed…
    assert secret not in r.text                 # …the credential shape is NOT


def test_unsealed_export_keeps_the_vaults_own_secret_keys(monkeypatch, quiet_bundle):
    """The credential KEY-redaction must not eat the Vault's own game content: a
    producerVault field literally named `secrets` (hidden character attributes) survives
    the unseal — only credential STRING shapes are scrubbed there."""
    monkeypatch.setenv("AUTH_ENABLED", "false")

    async def vault_with_secret_keys(user=None):
        return {"hiddenStory": [{"type": "scheme", "content": _VAULT_SENTINEL}],
                "cast": [{"name": "NPC", "secrets": ["a hidden past"],
                          "secretPlan": "backdoor the comp beast",
                          "trueGoals": ["win"], "hidden": {"threat": 0.9}}]}

    import importlib as _il
    _oe = _il.import_module("src.orwell_engine")
    monkeypatch.setattr(_oe, "producer_vault", vault_with_secret_keys)
    client = TestClient(_vault_app(), raise_server_exceptions=False, client=("127.0.0.1", 50000))
    r = client.get("/api/admin/debug-bundle?vault=1", headers=_ADMIN_HDRS)
    bundle = json.loads(r.content)
    assert bundle["producerVault"]["cast"][0]["secrets"] == ["a hidden past"]
    # A secret-SHAPED key with a STRING value would be eaten by the credential key-
    # redaction — the Vault section must apply only the credential STRING scrub.
    assert bundle["producerVault"]["cast"][0]["secretPlan"] == "backdoor the comp beast"
    assert bundle["producerVault"]["cast"][0]["hidden"]["threat"] == 0.9


def test_status_page_has_separate_spoiler_bundle_affordance(monkeypatch):
    # The fallback status page exposes a SEPARATE, explicitly-labelled spoiler download
    # (hitting ?vault=1) alongside the plain Vault-free bundle link.
    monkeypatch.setenv("AUTH_ENABLED", "false")
    client = TestClient(_vault_app(), raise_server_exceptions=False, client=("127.0.0.1", 50000))
    body = client.get("/admin/status").text
    assert 'href="/api/admin/debug-bundle" download' in body  # the plain link stays Vault-free
    assert 'id="bundle-vault"' in body                        # the separate spoiler control
    assert "/api/admin/debug-bundle?vault=1" in body          # which hits the opt-in
    assert "SPOILERS" in body


def test_admin_health_card_has_separate_spoiler_bundle_affordance():
    # The Settings Health & Logs card carries the SAME separate spoiler control in index.html,
    # wired through a confirm in admin.js. The plain download link stays Vault-free.
    import os
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    html = open(os.path.join(base, "static", "index.html"), encoding="utf-8").read()
    js = open(os.path.join(base, "static", "js", "admin.js"), encoding="utf-8").read()
    assert 'id="adm-health-bundle"' in html and "/api/admin/debug-bundle" in html
    assert 'id="adm-health-bundle-vault"' in html and "SPOILERS" in html
    assert "adm-health-bundle-vault" in js
    assert "/api/admin/debug-bundle?vault=1" in js
