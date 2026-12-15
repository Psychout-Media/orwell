"""Server-side tool safety policy."""

from __future__ import annotations

import logging
from typing import Optional, Set

logger = logging.getLogger(__name__)


# Tools regular/public users must not execute directly. These either expose
# server/runtime access, sensitive user data, external messaging, persistent
# state changes, or generic loopback/integration surfaces.
NON_ADMIN_BLOCKED_TOOLS = {
    "bash",
    "python",
    "read_file",
    "write_file",
    "edit_file",
    "grep",
    "glob",
    "ls",
    "search_chats",
    "manage_memory",
    "manage_skills",
    "manage_tasks",
    "manage_endpoints",
    "manage_mcp",
    "manage_webhooks",
    "manage_tokens",
    "manage_documents",
    "manage_settings",
    "api_call",
    "app_api",
    "send_email",
    "reply_to_email",
    "list_emails",
    "read_email",
    "resolve_contact",
    "manage_contact",
    "manage_calendar",
    "vault_search",
    "vault_get",
    "vault_unlock",
    "download_model",
    "serve_model",
    "serve_preset",
    "stop_served_model",
    "cancel_download",
    "adopt_served_model",
}


# Plan mode: the agent may investigate but must not mutate anything. Only these
# read-only/inspection tools stay enabled; everything else (writes, sends,
# manage_*, model serving, MCP, etc.) is blocked. Allowlist rather than blocklist
# so any newly added tool defaults to BLOCKED in plan mode — fail safe.
#
# bash/python are deliberately NOT here: the shell can mutate (write files, hit
# the network) and can't be constrained to read-only at the tool layer, so plan
# mode blocks it outright rather than relying on a prompt to keep it well-behaved.
# Code/file discovery is covered by the dedicated read-only tools below
# (read_file, grep, glob, ls) instead of freestyle shell.
PLAN_MODE_READONLY_TOOLS = {
    "read_file",
    "grep",
    "glob",
    "ls",
    "web_search",
    "web_fetch",
    "search_chats",
    "list_models",
    "list_sessions",
    "list_emails",
    "read_email",
    "list_served_models",
    "list_downloads",
    "list_cached_models",
    "search_hf_models",
    "list_serve_presets",
    "list_cookbook_servers",
    "resolve_contact",
    "chat_with_model",
    "ask_teacher",
}


# The agent's tool gate is a DENYLIST: execute_tool_block blocks any tool whose
# name is in `disabled_tools`. Plan mode's policy is the opposite — an allowlist
# (PLAN_MODE_READONLY_TOOLS). To apply an allowlist through a denylist, plan mode
# returns the inverse: every known tool name minus the allowlist.
#
# Known tool names come from FUNCTION_TOOL_SCHEMAS, but that source is imperfect:
# some tools are only XML-invocable (e.g. manage_notes, generate_image) and never
# appear there, and the import can fail outright. Either gap would drop a mutating
# tool from the subtraction and silently leave it enabled. This set is the static
# backstop for both: union it in so known mutators are always subtracted, and so a
# failed import still blocks them (fail closed, never open). Only mutators belong
# here — read-only tools are covered by the allowlist. Keep in sync when adding
# new mutating tools.
_PLAN_MODE_KNOWN_MUTATORS = {
    "write_file", "create_document", "edit_document", "update_document",
    "suggest_document", "manage_documents", "create_session", "manage_session",
    "send_to_session", "pipeline", "manage_memory", "manage_skills",
    "manage_tasks", "manage_notes", "manage_endpoints", "manage_mcp",
    "manage_webhooks", "manage_tokens", "manage_settings", "manage_contact",
    "manage_calendar", "api_call", "app_api", "ui_control",
    "send_email", "reply_to_email", "bulk_email", "delete_email",
    "archive_email", "mark_email_read", "download_model", "serve_model",
    "stop_served_model", "cancel_download", "adopt_served_model", "serve_preset",
    "generate_image", "edit_image", "trigger_research", "manage_research",
    # Shell is never read-only-safe; block it explicitly so it stays out of plan
    # mode even if the schema list fails to load.
    "bash", "python",
}


def plan_mode_disabled_tools() -> Set[str]:
    """Tool names to add to the denylist in plan mode.

    Plan mode allows only PLAN_MODE_READONLY_TOOLS. The gate is a denylist, so
    return the inverse: every known tool name minus the allowlist. Known names
    come from the function-tool schemas, backstopped by _PLAN_MODE_KNOWN_MUTATORS
    (see above) so XML-only tools and a failed schema import can't leave a mutator
    enabled. MCP tools are handled separately — the loop drops the MCP manager
    entirely in plan mode."""
    try:
        # agent_tools / tool_parsing / tool_schemas form a mutually-circular
        # cluster that only resolves cleanly when entered via agent_tools.
        # Import it first so the lazy schema import works even from a cold
        # import (e.g. tests) — not just after the app has wired everything up.
        import src.agent_tools  # noqa: F401
        from src.tool_schemas import FUNCTION_TOOL_SCHEMAS

        all_names = {
            (t.get("function") or {}).get("name")
            for t in FUNCTION_TOOL_SCHEMAS
        }
        all_names.discard(None)
    except Exception as exc:
        logger.warning("Unable to load tool schemas for plan-mode gating: %s", exc)
        all_names = set()
    # Subtract the allowlist from all known tool names (schema-derived plus the
    # static mutator backstop). Fail closed: if the schema import failed above,
    # the backstop alone still blocks known mutators.
    return (all_names | _PLAN_MODE_KNOWN_MUTATORS) - PLAN_MODE_READONLY_TOOLS


def is_public_blocked_tool(tool_name: Optional[str]) -> bool:
    """Return True when a non-admin/public user must not execute this tool.

    This is a security gate, so it fails CLOSED: a malformed non-string tool
    name can't be matched against the blocklist or the ``mcp__`` namespace, so
    it is treated as blocked rather than silently allowed through. ``None`` /
    empty string means there is no tool to gate.
    """
    if tool_name is None or tool_name == "":
        return False
    if not isinstance(tool_name, str):
        return True
    return tool_name in NON_ADMIN_BLOCKED_TOOLS or tool_name.startswith("mcp__")


def owner_is_admin_or_single_user(owner: Optional[str]) -> bool:
    """Return True for admins, or when auth is genuinely not configured yet (single-user build).

    SEC-3 — FAIL CLOSED on a config gap. This gate ultimately decides whether a caller may run
    the public-blocked tools (bash, python, file ops, …) via tool_execution. It grants admin to
    the sole local user when auth is unconfigured, but must NOT do so when the user store FAILED
    TO LOAD (corrupt/unreadable auth.json). Without this distinction a deployment that WAS
    configured would, on a degraded boot, report ``is_configured == False`` and hand arbitrary
    code execution to any unauthenticated caller. A genuine first-run (no file yet) is unaffected.
    """
    try:
        # Reuse the process-level AuthManager singleton (issue #966) instead of
        # constructing a fresh one (which re-reads auth.json/sessions.json) per
        # call. This is a request-free path, so fall back to the cached instance.
        from src.auth_helpers import shared_auth_manager

        auth = shared_auth_manager(fresh=True)
        # A load failure is a config gap, not a single-user build: deny (never grant admin).
        if getattr(auth, "load_failed", False):
            logger.warning("Auth store failed to load — failing closed on admin evaluation")
            return False
        if not auth.is_configured:
            return True
        return bool(owner and auth.is_admin(owner))
    except Exception as exc:
        logger.warning("Unable to evaluate owner admin status: %s", exc)
        return False


def owner_may_use_god_mode_tools(owner: Optional[str]) -> bool:
    """God-Mode/admin-tool exposure gate (CA-23/5c, 2026-07-05) — a NARROWER decision than
    ``owner_is_admin_or_single_user``, scoped strictly to whether `owner` may reach God-Mode-adjacent
    tooling (``NON_ADMIN_BLOCKED_TOOLS`` here, and the engine's admin-channel tools —
    ``inspectNonVaultState`` / ``overrideMechanic`` / ``configureGame`` / ``manageSandbox`` /
    ``sandboxHealth`` — gated the same way in ``tool_execution._owner_is_admin``).

    ``owner_is_admin_or_single_user`` auto-grants admin to EVERY caller when auth is unconfigured — a
    deliberate single-user-build convenience that several UNRELATED admin-surface checks
    (workspace_routes, email_helpers contacts, …) still rely on, and this function does not change
    that for them. But that convenience must NOT extend to God-Mode tooling in the GAME BUILD:
    Orwell's player channel is a distinct product surface from the inherited workspace, and "auth
    happens to be off" must never be read as "the player may reach bash/python/the vault_* trio/
    manage_settings/the engine's admin channel/…" just because this is a single-user deployment. So
    outside the game build this is identical to ``owner_is_admin_or_single_user``; inside it, the
    auth-unconfigured auto-grant is refused (fail closed) and only a genuinely authenticated admin
    passes. Scoped STRICTLY to this one decision — do not widen it into
    ``owner_is_admin_or_single_user`` itself, and do not change auth posture anywhere else (an owner
    call, not this lane's to make).
    """
    if not owner_is_admin_or_single_user(owner):
        return False
    try:
        from src.settings import game_build_enabled

        if not game_build_enabled():
            return True
        from src.auth_helpers import shared_auth_manager

        auth = shared_auth_manager(fresh=True)
        if getattr(auth, "load_failed", False):
            return False  # config gap — fail closed, same as owner_is_admin_or_single_user
        if not auth.is_configured:
            # Auth is genuinely unconfigured: the single-user convenience does not extend to
            # God-Mode tooling while the game build is live.
            return False
        return bool(owner and auth.is_admin(owner))
    except Exception as exc:
        logger.warning("Unable to evaluate God-Mode tool exposure for owner: %s", exc)
        return False


def blocked_tools_for_owner(owner: Optional[str]) -> Set[str]:
    """Tools to hide/disable for this owner under public-user policy."""
    if owner_may_use_god_mode_tools(owner):
        return set()
    return set(NON_ADMIN_BLOCKED_TOOLS)
