"""Feature 0070 / ORW-1526 — off-screen society texture: how an overheard scene SOUNDS (FE lane).

A model writes short, nameless sound lines for a fixed set of tones and writes each batch back
(``recordOffscreenSceneTexture``). The ENGINE keeps them and attaches one to a real overhear of a hidden
off-screen scene; it goes with that fact if the holder passes it on.

Hard rules:
- SEALED REQUEST (the Vault Wall) — the engine asks for the same tones whatever happened off screen, so
  neither this module nor the model ever learns of a scene, a person, a room or a day.
- NEVER surfaces a line to the player from here: the engine's overhear/gossip pathways are the only route.
- ONCE a season per tone — nothing is asked for after the bank is written, so no model is called again.
- FAIL-SOFT — no model OR no usable output means an overhear carries no sound line; play is never blocked.
- NOT a model lever — the narrator's manifest does not list these tools.

0062 zeitgeist consumer (BE-103 close-out): the frozen move-in world block (``worldSnapshotView().offscreenPrompt``)
is handed to each request as optional colour. Flavor only, fail-soft.
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Awaitable, Callable, Optional

logger = logging.getLogger(__name__)

def enrichment_enabled() -> bool:
    """ON by default (ORW-1526: built means on). Only a real boolean True counts, and any settings hiccup
    is off: ``bool("false")`` is True, so a malformed value must not switch paid calls on."""
    try:
        from src.settings import get_setting
        return get_setting("offscreen_texture_enrichment", True) is True
    except Exception:
        return False


# Lines asked for beyond what the engine keeps, so a screened-out line does not cost the whole batch.
SPARE_LINES = 3

LlmFn = Callable[[list], Awaitable[str]]           # messages -> completion text ("" on failure)
GetSkeletonsFn = Callable[[], Awaitable[list]]      # () -> list[OffscreenSceneSkeleton]
WriteFn = Callable[[str, list], Awaitable[dict]]    # (tone, lines) -> { ok: bool }
GetZeitgeistFn = Callable[[], Awaitable[str]]       # () -> the offscreen-channel zeitgeist block ("" if none)


# ── Prompt helpers ────────────────────────────────────────────────────────────────────────────────

def _voicing_messages(brief: str, wanted: int, zeitgeist: str = "") -> list[dict]:
    """The sealed request for one tone: a general brief and a count. Nothing about this game."""
    system = (
        "You write what can be heard through a wall in a shared house. Each line is one short sentence about "
        "HOW it sounds: tone, pace, pauses, laughter, small noises. Never give any words that were said, what "
        "it was about, or why. No names, no rooms, no numbers, no quotation marks, nothing about a game, votes "
        "or plans. Output only the lines, one per line, no list markers."
    )
    user = f"Write {wanted} different lines for this: {brief}.\n"
    if zeitgeist:
        user += (
            f"\nThe world they moved in with (optional color for a hummed tune or a laugh, never a topic):"
            f"\n{zeitgeist}\n"
        )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _lines_of(text: str, max_chars: int = 160) -> list[str]:
    """One cleaned line per output line (list markers and wrapping quotes removed; over-long lines dropped)."""
    out: list[str] = []
    for raw in (text or "").splitlines():
        line = re.sub(r"\s+", " ", re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s*", "", raw)).strip().strip('"\u201c\u201d').strip()
        if line and len(line) <= max_chars:
            out.append(line)
    return out


# ── Core orchestrator ─────────────────────────────────────────────────────────────────────────────

async def voice_scene(sk: dict, llm_fn: LlmFn, write_fn: WriteFn, zeitgeist: str = "") -> bool:
    """Write one tone's batch. Returns True if the engine kept it. Fail-soft: any error returns False."""
    try:
        wanted = int(sk.get("wanted") or 6) + SPARE_LINES
        lines = _lines_of(await llm_fn(_voicing_messages(sk["brief"], wanted, zeitgeist=zeitgeist)) or "")
        if not lines:
            return False
        result = await write_fn(sk["tone"], lines)
        return bool(result.get("ok"))
    except Exception as exc:  # failsoft-ok: handled-by-terminal (a per-tone fault returns False; run_enrich AGGREGATES the failed count and RED-records ONCE per run; an overhear just carries no sound line)
        logger.debug("[offscreen-texture] voice_scene failed for %s: %s", sk.get("tone"), exc)
        return False


async def enrich_tick(get_skeletons_fn: GetSkeletonsFn, llm_fn: LlmFn, write_fn: WriteFn,
                       get_zeitgeist_fn: Optional[GetZeitgeistFn] = None) -> dict:
    """Fan out: read skeletons for the current tick, voice each in parallel (budget-capped), write
    them back. Returns a summary dict. Never raises — any failure is logged and skipped.

    ``get_zeitgeist_fn``, if given, is called ONCE per tick to fetch the shared move-in world block
    (0062 §5, the G5 close-out) and every scene voiced this tick receives the SAME block — fail-soft:
    any error or falsy result resolves to "" (byte-identical to omitting the arg)."""
    try:
        skeletons = await get_skeletons_fn()
    except Exception as exc:
        # #1599: a skeleton READ that RAISES is a genuine engine/transport fault (an empty roster
        # returns [], not a raise) — surface it RED; the deterministic templates stand. enrich_tick
        # swallows-and-returns here (run_enrich's terminal only ledgers a RAISE), so record directly.
        logger.warning("[offscreen-texture] getOffscreenSceneSkeletons failed: %s", exc)
        try:
            from src import log_rings
            log_rings.record_soft_failure("offscreen-texture:skeletons-read-failed", exc,
                                          corrected="no-sound-lines")
        except Exception:  # pragma: no cover — failsoft-ok: recorder-self
            pass
        return {"voiced": 0, "total": 0, "error": str(exc)}

    if not isinstance(skeletons, list) or not skeletons:
        return {"voiced": 0, "total": 0}

    batch = skeletons  # the engine's fixed tones (four), each asked once a season
    total = len(batch)

    zeitgeist = ""
    if get_zeitgeist_fn is not None:
        try:
            zeitgeist = await get_zeitgeist_fn() or ""
        except Exception as exc:  # failsoft-ok: flavor-only (0062 §6) — never blocks voicing
            logger.debug("[offscreen-texture] zeitgeist fetch failed: %s", exc)
            zeitgeist = ""

    tasks = [voice_scene(sk, llm_fn, write_fn, zeitgeist=zeitgeist) for sk in batch]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    voiced = sum(1 for r in results if r is True)

    logger.debug("[offscreen-texture] tick voiced %d/%d scenes", voiced, total)
    return {"voiced": voiced, "total": total}


# ── Live wiring (best-effort; graceful no-op when no model) ──────────────────────────────────────

async def run_enrich(owner: Optional[str] = None) -> dict:
    """Resolve the live deps and write whatever sound lines the engine still asks for. A no-op (not
    voiced) when no model resolves.

    Kicked at game start and after an advance (via :func:`kickoff_enrich`).
    Best-effort + background — never blocks the game advance. Uses the SAME proven plumbing as the
    other FE-driven write-backs: the shared utility-LLM resolver (``orwell_cast_authoring``) and the
    engine player-channel client (``orwell_engine``).

    A no-op when the setting is off, and when the engine asks for nothing (the bank is written), so no
    model is resolved or called then."""
    if not enrichment_enabled():
        return {"voiced": 0, "total": 0, "reason": "disabled"}
    from src import orwell_engine
    try:
        wanted = await orwell_engine.get_offscreen_scene_skeletons(user=owner)
    except Exception as exc:
        logger.warning("[offscreen-texture] getOffscreenSceneSkeletons failed: %s", exc)
        try:
            from src import log_rings
            log_rings.record_soft_failure("offscreen-texture:skeletons-read-failed", exc,
                                          corrected="no-sound-lines", user=owner)
        except Exception:  # pragma: no cover — failsoft-ok: recorder-self
            pass
        return {"voiced": 0, "total": 0, "error": str(exc)}
    if not wanted:
        return {"voiced": 0, "total": 0}
    strict = False
    try:
        from src import enrichment_policy
        strict = enrichment_policy.is_strict()
    except Exception:
        strict = False
    try:
        from src.orwell_cast_authoring import _resolve_llm_fn, resolve_prose_llm_fn  # the shared background-utility completion
    except Exception:
        return {"voiced": 0, "total": 0, "reason": "no-model"}

    llm_fn = await resolve_prose_llm_fn(_resolve_llm_fn, owner)  # ORW-387: a prose prompt; json_object makes a strict provider answer 400
    if llm_fn is None:
        # STRICT enrichment policy (owner directive 2026-07-11): an unwired class is a LOUD failure —
        # an ERROR + an admin-visible ledger entry. Soft: the legacy silent debug line, byte-identical.
        if strict:
            enrichment_policy.record_failure(
                owner, "offscreen-texture", "no model resolved for the off-screen-texture call class",
                detail="an overhear must not silently lose its sound under the strict policy")
        else:
            logger.debug("[offscreen-texture] no utility model — overhears carry no sound line")
        return {"voiced": 0, "total": 0, "reason": "no-model"}

    async def get_skeletons() -> list:
        return wanted

    async def write_back(tone: str, lines: list) -> dict:
        return await orwell_engine.record_offscreen_scene_texture(tone, lines, user=owner)

    # G5 close-out (BE-103): read the frozen move-in zeitgeist's off-screen-channel block (0062 §5) so
    # off-screen society/gossip prose is colored by the SAME shared world the player's own scenes are.
    # Fail-soft + flavor-only (§6) — a read failure or an absent snapshot just yields "" (byte-identical
    # to the pre-wiring prompt); it never blocks voicing.
    async def get_zeitgeist() -> str:
        try:
            view = await orwell_engine.world_snapshot_view(user=owner)
        except Exception as exc:
            # #1599 loud fail-soft: a genuine worldSnapshotView read fault is a real error on a
            # risk surface — record it RED-eligible (WARNING) rather than swallow it, matching the
            # skeletons-read/enrich-run siblings. Flavor-only ⇒ auto-corrected to the un-colored
            # prompt (byte-identical to pre-wiring); it never blocks voicing.
            logger.warning("[offscreen-texture] worldSnapshotView failed: %s", exc)
            try:
                from src import log_rings
                log_rings.record_soft_failure("offscreen-texture:zeitgeist-read-failed", str(exc),
                                              corrected="uncolored-prompt", user=owner)
            except Exception:  # pragma: no cover — failsoft-ok: recorder-self
                pass
            return ""
        if not isinstance(view, dict):
            return ""
        return view.get("offscreenPrompt") or ""

    try:
        result = await enrich_tick(get_skeletons, llm_fn, write_back, get_zeitgeist_fn=get_zeitgeist)
    except Exception as exc:
        # #1599 (CodeRabbit): a whole-tick enrichment CRASH must show RED regardless of policy. The
        # strict branch already RED-records via enrichment_policy.record_failure → record_overseer(ok=False);
        # under the DEFAULT (non-strict) policy the crash would otherwise only LOG, so record it RED here.
        # Split by policy (exactly one RED record per policy — never a double). enrich_tick's OWN skeleton-read
        # failure is already recorded inside it and returns a dict WITHOUT raising, so it never reaches here.
        logger.warning("[offscreen-texture] run_enrich failed: %s", exc)
        if strict:
            enrichment_policy.record_failure(
                owner, "offscreen-texture", "off-screen texture enrichment failed", detail=str(exc))
        else:
            try:
                from src import log_rings
                log_rings.record_soft_failure("offscreen-texture:enrich-run-failed", str(exc),
                                              corrected="no-sound-lines", user=owner)
            except Exception:  # pragma: no cover — failsoft-ok: recorder-self
                pass
        return {"voiced": 0, "total": 0, "error": str(exc)}
    # #1599 (Greptile P1): ANY per-scene voicing fault must show RED — voice_scene absorbs each LLM/write
    # fault as False, so a PARTIAL run (some voiced, some failed) would otherwise reach no recorder. Record
    # ONE RED per tick when failed>0 (aggregated, not per-scene); this SUBSUMES the 0/N complete-failure
    # case (voiced==0 ⇒ failed==total). RED-but-auto-corrected: the deterministic templates stand. The
    # except/crash path above returns total=0 ⇒ failed=0, so it stays covered there (no double-record).
    failed = 0
    if isinstance(result, dict):
        failed = int(result.get("total") or 0) - int(result.get("voiced") or 0)
    if failed > 0:
        try:
            from src import log_rings
            log_rings.record_soft_failure(
                "offscreen-texture:enrich-run-failed",
                f"{failed} of {result.get('total')} sound-line batch(es) were not kept",
                corrected="no-sound-lines", user=owner)
        except Exception:  # pragma: no cover — failsoft-ok: recorder-self
            pass
    # #617: voiced texture landed on the live game — push a server-side "game-updated" so open
    # pages reconcile now instead of waiting for the next poll. Best-effort/fail-soft.
    if isinstance(result, dict) and result.get("voiced"):
        try:
            from src import orwell_game_session
            orwell_game_session.publish_game_updated(owner)
        except Exception:
            pass
    return result


# Per-user in-flight guard: prevents a second advance from launching an overlapping enrichment run
# for the same user while one is still voicing. Cleared in `finally`, so the NEXT tick runs normally.
_IN_FLIGHT: set[str] = set()


def _key(owner: Optional[str]) -> str:
    return owner or "default"


def kickoff_enrich(owner: Optional[str] = None) -> None:
    """Fire-and-forget the off-screen texture enrichment in the background after an advance tick.
    Never blocks the advance; never raises into the caller. A per-user in-flight guard drops a second
    overlapping run for the same user (the next tick, after this one finishes, runs normally)."""
    if not enrichment_enabled():  # #1936 — don't even schedule a task (no model resolve, no engine read)
        return
    k = _key(owner)
    if k in _IN_FLIGHT:
        return
    _IN_FLIGHT.add(k)

    async def _runner():
        try:
            await run_enrich(owner)
        except Exception as e:  # pragma: no cover - defensive
            # #1599: run_enrich records its own failures but its resolver call is un-wrapped; a raise
            # here means the whole tick silently degraded with no record — surface it RED. Templates stand.
            logger.warning("[offscreen-texture] background enrichment failed: %s", e)
            try:
                from src import log_rings
                log_rings.record_soft_failure("offscreen-texture:background-run-failed", e,
                                              corrected="no-sound-lines", user=owner)
            except Exception:  # pragma: no cover — failsoft-ok: recorder-self
                pass
        finally:
            _IN_FLIGHT.discard(k)

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_runner())
    except RuntimeError:
        # No running loop (a sync caller / test) — run to completion synchronously.
        try:
            __import__("src.llm_core", fromlist=["run_isolated"]).run_isolated(_runner())
        except Exception:  # pragma: no cover - defensive
            _IN_FLIGHT.discard(k)
