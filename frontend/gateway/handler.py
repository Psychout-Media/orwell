"""Gateway turn handler for the multi-platform gateway (feature 0072).

Routes an inbound platform message to the player's game over the existing Vault-free
MCP player channel (src.orwell_engine), then scrubs the reply before delivery.

The game-build flag is always ON for the gateway — platform players reach only the
keep-set game tools; inherited-workspace tools (the drop-set) are unavailable by
construction (the engine player channel never exposes them).

Architecture note: this module calls :mod:`src.orwell_engine` directly, the same
thin async HTTP client the web FE uses.  It does NOT import any TS port or Vault
adapter — Vault-safe by inheritance.
"""

from __future__ import annotations

import logging
import os
from typing import Optional

from .consequence import fold_gateway_turn
from .pairing import get_paired_user
from .scrub import scrub_for_platform
from routes.chat_helpers import screen_knowledge_wall, screen_presence_wall
from src.agent_loop import _scrub_inline_planning_leak

logger = logging.getLogger(__name__)

# The game build is structurally ON for gateway turns: no inherited-workspace tools.
# This sentinel is used in tests; the real enforcement is the engine player channel
# only exposing keep-set tools.
GATEWAY_GAME_BUILD = True

_UNPAIRED_MSG = (
    "You are not paired to an Orwell account. "
    "Send /pair in this chat to get a pairing code, then enter it in the Orwell settings."
)
_ENGINE_ERROR_MSG = (
    "The game engine is unavailable right now. Please try again in a moment."
)


async def handle_platform_turn(
    platform_id: str,
    platform_identity: str,
    message_text: str,
    *,
    orwell_user: Optional[str] = None,
) -> str:
    """Route an inbound platform message to the player's game and return the scrubbed reply.

    Parameters
    ----------
    platform_id:
        The adapter's ``platform_id`` (e.g. ``"telegram"``).  Used only for logging.
    platform_identity:
        The fully-qualified platform identity (e.g. ``"telegram:123456"``).
    message_text:
        The player's raw message text from the messaging platform.
    orwell_user:
        Optional override: if supplied the pairing lookup is skipped (used in tests
        that inject a user directly without a full pairing store).

    Returns the scrubbed reply string ready for delivery to the messaging platform.
    The scrub chokepoint (:func:`.scrub.scrub_for_platform`) fires unconditionally.
    """
    # 1. Resolve the orwell user via the pairing store (or the test override)
    user = orwell_user or get_paired_user(platform_identity)
    if user is None:
        logger.info(
            "gateway: unpaired identity %s on platform %s", platform_identity, platform_id
        )
        # Scrub even the unpaired message (invariant: chokepoint always fires)
        return scrub_for_platform(_UNPAIRED_MSG)

    # 2. Call the engine via the player channel with x-orwell-user = user.
    #    Reuse the same Vault-free orwell_engine client the web FE uses — no new HTTP
    #    client, no Vault import, no special plumbing.
    reply = await _call_player_turn(user, message_text)

    # 3. Scrub before delivery — the chokepoint must fire regardless of reply source.
    return scrub_for_platform(reply)


async def _call_player_turn(user: str, message_text: str) -> str:
    """Drive one player turn over the MCP player channel.

    For the gateway's first wave (Telegram), we use a lightweight single-call path:
    ``getMomentPrompt`` to get the current game context, then a simple narration call.
    This avoids importing the full streaming agent loop (which is optimised for the
    browser's SSE/streaming path) while still going through the correct Vault-free
    player channel.

    The gateway does NOT stream partial deltas — it waits for the full reply, scrubs
    it, and delivers it as a single message.  Streaming per-platform is a follow-on.
    """
    try:
        from src import orwell_engine
    except ImportError as exc:
        logger.error("gateway: cannot import orwell_engine: %s", exc)
        return _ENGINE_ERROR_MSG

    # Get the current game state (Vault-free visible projection)
    try:
        game_state = await orwell_engine.get_game_state(user=user)
    except orwell_engine.EngineToolError as exc:
        if exc.no_game:
            return scrub_for_platform(
                "No active game found for your account. "
                "Start a new game at the Orwell web interface first."
            )
        logger.warning("gateway: get_game_state failed for user %s: %s", user, exc)
        return _ENGINE_ERROR_MSG
    except Exception as exc:
        logger.warning("gateway: engine unreachable for user %s: %s", user, exc)
        return _ENGINE_ERROR_MSG

    # Get the moment prompt (the game master's framing for the current beat)
    try:
        moment_data = await orwell_engine.get_moment_prompt(
            moment=None, user=user
        )
        moment_prompt = (
            moment_data.get("systemPrompt", "")
            if isinstance(moment_data, dict)
            else str(moment_data or "")
        )
    except Exception as exc:
        logger.warning("gateway: get_moment_prompt failed for user %s: %s", user, exc)
        moment_prompt = ""

    # Build a concise system prompt for the gateway turn.
    # The gateway does not run the full agent loop — it makes a single narration call
    # using the moment prompt as context.  This is intentionally lightweight.
    system_prompt = _build_gateway_system_prompt(moment_prompt, game_state)

    # Make the narration call via the configured LLM endpoint.
    # The gateway shares the app-level LLM configuration (default model/endpoint).
    try:
        reply = await _narrate_gateway_turn(
            system_prompt=system_prompt,
            user_message=message_text,
            user=user,
        )
    except Exception as exc:
        logger.warning("gateway: narration failed for user %s: %s", user, exc)
        return _ENGINE_ERROR_MSG

    # 2026-07-22 R-VLT-3: Vault Wall guards — knowledge wall, presence wall,
    # inline-planning scrub.  The web agent_loop applies these pre-emission
    # (agent_loop.py:6902-6905, 7072-7073); the gateway path was missing them
    # entirely.  All three are callable from the gateway context (owner-keyed,
    # no request-scoped deps).
    try:
        # Inline-planning scrub first: catches GLM-4.7's untagged content-channel
        # planning
        reply = _scrub_inline_planning_leak(
            reply, reasoning_empty=True, at_bubble_start=True
        )
    except Exception:
        pass  # fail-soft: a scrub hiccup never drops the reply
    if reply:
        try:
            reply = await screen_knowledge_wall(user, reply)
        except Exception:
            pass
        try:
            reply = await screen_presence_wall(user, reply)
        except Exception:
            pass

    # ORW-1750: the web path's closing "one check" (ORW-1249), the same function with the same switch and the same
    # fail-closed posture. It reads only the Vault-free player projection (the check's own snapshot read) and the
    # knowledge wall's Vault-free manifest.
    if not reply:
        return _ENGINE_ERROR_MSG  # nothing passed the walls: no scene was shown, so none is folded (ORW-1751)
    reply, delivered = await _one_check_gateway_reply(user, message_text, reply, system_prompt)
    reply = scrub_for_platform(reply)
    if not delivered or not reply:
        return reply or _ENGINE_ERROR_MSG  # the pause line (or nothing): the draft was never sent, so nothing is folded (ORW-1751)

    # ORW-1751: the fold runs LAST, on the text the player is sent (after the walls, the one check and the platform
    # scrub), as the web path banks its scene belt on the checked reply (agent_loop `_oc_check` sets `cleaned_round` to the
    # shown text, "" on a pause). A sentence a wall cut or a phantom the check rewrote never becomes a recorded scene.
    await _fold_delivered_turn(user, message_text, reply, game_state)
    return reply


async def _fold_delivered_turn(user: str, message_text: str, delivered: str, game_state) -> None:
    """Fold the hidden-layer consequence of the scene the player was SENT (`delivered`), then tell the user's web devices."""
    # 2026-07-22 gap-audit G1 fix: fold this turn's hidden-layer consequence (mandate #4 /
    # feature 0023 — "never ship an action that is narrated but never recorded"). Every prior
    # gateway turn called ONLY read tools, so no mutating engine call ever fired here and
    # Orchestrator.commitPlayerTurn's per-turn bounded off-screen tick never ran either (see
    # src/composition/runtime.ts's registry.setCommit funnel — recordInteraction is the ONLY
    # mutating call in this path, so it is what wakes the tick). fold_gateway_turn is a
    # self-contained mirror of the streaming loop's 0055 _auto_record_scene belt — it does NOT
    # import agent_loop.py — and is fail-soft by construction (never raises); still guarded here
    # so a future change to it can never turn a consequence-fold hiccup into a lost reply.
    try:
        await fold_gateway_turn(user, message_text, delivered, (game_state or {}).get("house") or [])
    except Exception as exc:
        logger.warning("gateway: consequence fold raised unexpectedly for user %s: %s", user, exc)
        from src import log_rings
        log_rings.record_soft_failure("gateway:consequence-fold-raised", exc, user=user)

    # 2026-07-22 R-PAR-4 fix (#1879): push game-updated so every web device on the
    # user's canonical session reconciles its HUD instantly instead of waiting for
    # the next poll (which under default-ON WS mode is cancelled entirely —
    # orwellStatusPanel.js:852-877). Best-effort, fail-soft — polling is the
    # correctness floor.
    try:
        from src import orwell_game_session
        orwell_game_session.publish_game_updated(user)
    except Exception:
        logger.debug("gateway: game-updated publish skipped", exc_info=True)


async def _one_check_gateway_reply(user: str, message_text: str, reply: str, system_prompt: str) -> tuple:
    """ORW-1750: run `one_check_turn.check_turn` (the web path's ORW-1249 check, never a copy) over the whole gateway reply.

    Active exactly when the web path's check is (`agent_loop.one_check_active`: `game_one_check` and the hold, both ON
    by default; `game_one_check` False is the shared rollback). The verdict is applied as the web path applies it:
    pass => the reply unchanged; rewritten / plain => the checked text (the one rewrite, else the engine's plain line);
    pause (the state unreadable, nothing composable) => the honest pause line. A check that raises has not passed: the
    pause line, never the unchecked draft (decision O3). Returns (text to send, delivered): delivered is False for the pause line, whose turn shows
    no scene and so folds none (ORW-1751)."""
    from src.agent_loop import _NARRATOR_AWAY_LINE, one_check_active
    if not one_check_active("game"):
        return reply, True
    from src import one_check_turn
    try:
        messages = await _gateway_messages(system_prompt, message_text, user)

        async def rewrite(msgs):
            return await _rewrite_gateway_turn(msgs, user)
        v = await one_check_turn.check_turn(user, reply, messages=messages, rewrite=rewrite, player_msg=message_text)
    except Exception as exc:
        logger.warning("gateway: one check raised for user %s: %s", user, type(exc).__name__)
        from src import log_rings
        log_rings.record_soft_failure("gateway:one-check-raised", exc, corrected="fail-closed:pause-line", user=user)
        v = one_check_turn.Verdict("pause", None, 0, (), 0, 0, 0, 0)
    logger.info("gateway " + one_check_turn.journal_line(v))
    if v.result in ("rewritten", "plain"):
        text = scrub_for_platform(v.text or "")
        return (text, True) if text else (_NARRATOR_AWAY_LINE, False)
    if v.result == "pause":
        try:
            from src import enrichment_policy
            enrichment_policy.record_runtime_failure(user, "narrator-runtime", "the one check could not judge a gateway reply (game state unreadable or no plain line); the pause line was sent")
        except Exception as exc:  # failsoft-ok: the alarm is a signal only; the pause line still goes out
            logger.debug("gateway: one-check pause alarm skipped: %s", exc)
        return _NARRATOR_AWAY_LINE, False
    return reply, True


async def _rewrite_gateway_turn(msgs: list, user: str) -> str:
    """ORW-1750: the check's ONE rewrite call for a gateway turn: the narrator's own model, no tools (the check bounds it
    at 12 s). A reply that tries to call a tool is no rewrite (""). The text passes the same walls the draft passed (the
    inline-planning scrub, the knowledge wall, the presence wall) before the check judges it again."""
    llm_fn = await _resolve_gateway_llm(user)
    if llm_fn is None:
        return ""
    result = await llm_fn(msgs)
    raw = result if isinstance(result, str) else ((result.get("content") or result.get("text") or "") if isinstance(result, dict) else str(result or ""))
    from src.tool_parsing import tool_call_opener_index
    raw = (raw or "").strip()
    if not raw or tool_call_opener_index(raw) >= 0:
        return ""
    text = _scrub_inline_planning_leak(raw, reasoning_empty=True, at_bubble_start=True)
    if text:
        text = await screen_knowledge_wall(user, text)
    if text:
        text = await screen_presence_wall(user, text)
    return (text or "").strip()


def _build_gateway_system_prompt(moment_prompt: str, game_state: dict) -> str:
    """Build a concise system prompt for a gateway (messaging platform) turn.

    The messaging platform has no accordion, no decision cards, no streaming UI —
    so the prompt tells the model to deliver a single self-contained reply in plain
    text (no Markdown tables, minimal formatting) that works in a chat message.
    """
    parts = []
    if moment_prompt:
        parts.append(moment_prompt)
    parts.append(
        "\n\n[GATEWAY MODE: you are responding via a messaging platform. "
        "Deliver a single, self-contained reply in plain text. "
        "No markdown tables or complex formatting. "
        "If there is a pending decision, present the options as a numbered list. "
        "Never reveal reasoning, operator notes, or internal tool IDs.]"
    )
    return "\n".join(parts)


async def _narrate_gateway_turn(
    system_prompt: str,
    user_message: str,
    user: str,
) -> str:
    """Make a single LLM narration call for a gateway turn.

    Uses the app-level model configuration (same as the web chat).  Returns the
    assistant's reply text, or raises on failure.
    """
    # NARR-1 (#620): `_resolve_llm_fn` lives in `orwell_cast_authoring`, NOT `agent_loop` — the old
    # import raised ImportError every turn, so the gateway ALWAYS returned the "not configured"
    # placeholder and never actually narrated. It is ALSO an async resolver keyed by `owner` that
    # returns an `LlmFn` taking a `messages: list[dict]` and returning a string (no `system=`/`stream=`
    # kwargs). Use the real contract: resolve over the user's model, then pass a system + user message
    # pair (the resolver hands the whole list to the completion).
    llm_fn = await _resolve_gateway_llm(user)

    if llm_fn is None:
        # No LLM configured — return a helpful placeholder
        return (
            "The narration model is not configured. "
            "Set a default model in Orwell settings to enable messaging-platform play."
        )

    messages = await _gateway_messages(system_prompt, user_message, user)
    try:
        result = await llm_fn(messages)
        # The resolver's LlmFn returns the assembled assistant text; tolerate a dict shape too.
        if isinstance(result, str):
            return result
        if isinstance(result, dict):
            return result.get("content") or result.get("text") or str(result)
        return str(result)
    except Exception as exc:
        logger.warning("gateway _narrate_gateway_turn: LLM call failed: %s", exc)
        raise


async def _resolve_gateway_llm(user: str):
    """The narrator's model for a gateway turn (the app-level default), or None when none resolves. Shared by the
    narration call and the one check's rewrite (ORW-1750), so both use the same model."""
    try:
        from src.orwell_cast_authoring import _resolve_llm_fn, resolve_prose_llm_fn  # type: ignore[attr-defined]
        return await resolve_prose_llm_fn(_resolve_llm_fn, user)  # ORW-387: a prose prompt; json_object makes a strict provider answer 400
    except Exception as exc:
        logger.warning("gateway _narrate_gateway_turn: model resolve failed: %s", exc)
        return None


async def _gateway_messages(system_prompt: str, user_message: str, user: str) -> list:
    """The narration call's messages: the system prompt, the recent gateway narration, the player's message. The one
    check's rewrite (ORW-1750) is asked over the same messages."""
    # R-PAR-4 (#1879): feed recent gateway narration history (last N=5 turns)
    # so the gateway can remember its own prior replies in the shared transcript
    # surface. History is stored per-user via the orwell_game_session's canonical
    # session transcript — we load the latest few assistant messages.
    recent_history = []
    try:
        from src import orwell_game_session as _ogs
        from core import models as _models
        canonical_sid = _ogs.get_game_session(user)
        if canonical_sid and _models._session_manager:
            sess = _models._session_manager.get_session(canonical_sid)
            for msg in list(sess.history)[-10:]:
                if hasattr(msg, "role") and msg.role == "assistant":
                    recent_history.append({"role": "assistant", "content": msg.content})
                    if len(recent_history) >= 5:
                        break
                elif isinstance(msg, dict) and msg.get("role") == "assistant":
                    recent_history.append({"role": "assistant", "content": msg.get("content", "")})
                    if len(recent_history) >= 5:
                        break
    except Exception:
        logger.debug("gateway: narration history load failed", exc_info=True)

    messages = [{"role": "system", "content": system_prompt}]
    if recent_history:
        messages.extend(reversed(recent_history))
    messages.append({"role": "user", "content": user_message})
    return messages
