"""Feature 0065 — cast pre-warm orchestration (FE side).

The owner ruling: the player must start the actual game with a FULLY WARMED AUTHORSHIP before any
portrait is ever generated.

* **Author warm** fires at the earliest opportunity (a model is selectable, before the season begins):
  the engine pre-seeds the player-INDEPENDENT cast and the FE deeply authors it in the background,
  writing each profile back to the engine (``recordCastProfile``).
* **Portrait warm** is HELD until the first interview turn and, when it runs, WAITS for author warm to
  fully finish before generating any face — so portraits always read a finished, deeply authored store.

Both are idempotent per user and best-effort: with no model configured, author warm no-ops and portrait
warm declines (``createCharacter``'s own fallback then owns portraits). The author-done gate is released
on authoring completion *whether it succeeded or failed*, so portrait warm can never hang.
"""
from __future__ import annotations

import asyncio
import logging
import random
from typing import Optional

from src import orwell_retry_policy as RP  # ORW-1486: the one failure policy (retry until right, the persisted retry list)

logger = logging.getLogger(__name__)

# -- ORW-1486: every swallowed cast-start failure is retried and recorded -------------------------------------------------------------
# The retry-list kinds this module owns (their handlers are registered at the bottom). Each item names the owner and one step; the
# payload is empty (ids only). The handlers drop an item that no longer applies (the season started, or a new one replaced it).
WARM_KIND = "cast-warm"            # PW1-PW3: the whole cast warm (pre-seed, genesis, authoring) did not land
STAGE_KIND = "warm-stage"          # PW4: one warm stage (item: genesis | house | identity) raised
WORLD_KIND = "world-capture"       # PW7: the move-in world snapshot
BUFFER_KIND = "pregame-buffer"     # PW7: the pre-game producer persona / habits buffer did not start (item: producer | habits)
NEXT_KIND = "next-season-warm"     # PW7: the finale-day next-season warm
PORTRAIT_KIND = "portrait-start"   # PW5, PW8, RT1-RT3: cast faces owed that a failed start or a timed-out gate left unshot
RESET_STEP_ATTEMPTS = 3            # PW6: a season-reset sub-step is tried this many times at once (see reset_user_season)


def _why(e) -> str:
    return e if isinstance(e, str) else "raised:" + type(e).__name__


def defer(step: str, e, *, kind: str, user: Optional[str], item: str = "season", substitute: str = "retry-pending") -> bool:
    """ORW-1486: a swallowed cast-start failure: record it (substitute-in-place-retry-pending) and list the item for the retry worker.
    `e` is an exception (only its class name is kept) or a short machine reason. Never raises."""
    try:
        return RP.defer_now("prewarm:" + step, _why(e), kind=kind, owner=user, item=item, substitute=substitute, reason=_why(e))
    except Exception as e2:  # pragma: no cover - failsoft-ok: the recorder must never break the warm
        logger.info("[prewarm] could not list %s: %s", step, type(e2).__name__)
        return False


def _record(step: str, why: str, *, outcome: str, user: Optional[str], corrected: str, item: str = "season") -> None:
    try:
        from src import log_rings
        log_rings.record_soft_failure("prewarm:" + step, why, corrected=corrected, outcome=outcome, user=user, item=item)
    except Exception:  # pragma: no cover - failsoft-ok: the recorder must never break the warm
        pass

# Portrait warm waits at most this long for author warm before shooting anyway. The seeded floor is still
# a complete cast, and a later store change is caught by the portrait re-shoot backstop — so an authoring
# run that overruns the budget never strands the player without faces. Generous: 15 sequential authoring
# LLM calls can take minutes, and the casting interview usually outlasts them.
_AUTHOR_WARM_TIMEOUT = 15 * 60.0

# ── NEXT-SEASON char-data warm (the finale-day trigger) ───────────────────────────────────────
# TRUE advance-warm (the engine now supports it directly): when the CURRENT season's finale day begins,
# the FE fires `preSeedNextSeason`, which warms the NEXT season's cast off a NEW seed into a per-user
# HOLDING STORE (engine registry level + a durable mirror) that survives the sandbox rotation — WITHOUT
# touching the active season. The FE then deeply authors the held cast in the background (write-back onto
# the holding store), releasing the author-done gate Phase-2 portraits gate off. The confirmed cutover
# ADOPTS the held cast. No FE poll-until-the-one-game-sandbox-frees-up is needed any longer; this is a
# single real warm fired as a fire-and-forget background task. Best-effort, idempotent, fail-soft: no
# model/provider ⇒ the engine still warms the deterministic floor and the gate releases on it.


def _prompt_id(entry) -> Optional[str]:
    """The houseguest id a portrait prompt belongs to (the gating key)."""
    if not isinstance(entry, dict):
        return None
    hid = entry.get("houseguestId") or entry.get("id")
    return str(hid) if hid else None


class _Warm:
    __slots__ = ("seed", "prompts", "author_done", "author_started", "portraits_started",
                 "npc_authored", "attempts", "retry_task", "kick", "interview_over", "ok",
                 "identity_applied", "deps")

    def __init__(self) -> None:
        self.seed = None
        self.prompts: list = []
        self.author_done = asyncio.Event()  # whole-cast done (success OR failure) — the fallback gate
        self.author_started = False
        self.portraits_started = False
        # Per-NPC completion gates (#7): an Event per houseguest id, set the moment THAT NPC's
        # authoring write-back lands, so its portrait shoots as soon as it is authored — never before.
        self.npc_authored: dict[str, asyncio.Event] = {}
        # Self-healing (stage 0): a warm that ended failed is retried with backoff until it succeeds or
        # the interview ends. `kick` skips the current wait (a later prewarm call / a finalize refusal).
        self.attempts = 0
        self.retry_task = None
        self.kick: Optional[asyncio.Event] = None
        self.interview_over = False
        self.ok = False
        self.identity_applied = False
        self.deps: dict = {}

    def npc_event(self, hid: str) -> asyncio.Event:
        ev = self.npc_authored.get(hid)
        if ev is None:
            ev = asyncio.Event()
            self.npc_authored[hid] = ev
        return ev


_STATE: dict[str, _Warm] = {}

# The finale-day next-season warm runs a background poll TASK per user (it must outlive the
# per-season `_Warm` reset that fires at next-season confirm — the poll is what RE-warms the fresh
# cast right after the sandbox rotates). Kept in its own registry so `reset()` (a per-season gate
# drop) never cancels an in-flight finale-day warm; only an explicit `cancel_next_season` / a global
# reset tears it down.
_NEXT_SEASON_TASKS: dict[str, "asyncio.Task"] = {}


def _key(user: Optional[str]) -> str:
    return user or "default"


def _state(user: Optional[str]) -> _Warm:
    k = _key(user)
    st = _STATE.get(k)
    if st is None:
        st = _Warm()
        _STATE[k] = st
    return st


def cancel_next_season(user: Optional[str] = None) -> None:
    """Tear down a user's armed finale-day next-season warm poll (``user=None`` cancels everyone).
    Best-effort: a completed/absent task is a no-op."""
    keys = list(_NEXT_SEASON_TASKS) if user is None else [_key(user)]
    for k in keys:
        task = _NEXT_SEASON_TASKS.pop(k, None)
        if task is not None and not task.done():
            try:
                task.cancel()
            except Exception:  # pragma: no cover - defensive
                pass


def reset(user: Optional[str] = None) -> None:
    """Drop a user's per-season warm GATE (a new game / season / factory reset) so the next OOBE warms
    afresh. ``user=None`` clears everyone (a global reset).

    Note: this clears only the per-season `_Warm` gate, NOT an armed finale-day next-season poll — that
    poll deliberately OUTLIVES the confirm-time reset so it can re-warm the fresh cast once the sandbox
    rotates. A GLOBAL reset (``user=None``) does cancel the polls too, since nothing should survive a
    process-wide wipe."""
    if user is None:
        for _st in list(_STATE.values()):
            _cancel_retry(_st)
        _STATE.clear()
        _WORLD.clear()
        cancel_next_season(None)
    else:
        _WORLD.pop(_key(user), None)
        _old = _STATE.pop(_key(user), None)
        if _old is not None:
            _cancel_retry(_old)
    try:  # ORW-1212: the pre-game buffer jobs belong to the season being dropped
        from src import orwell_pregame_buffer
        orwell_pregame_buffer.reset(user)
    except Exception:  # failsoft-ok: best-effort
        pass


def reset_user_season(user: Optional[str]) -> None:
    """Drop the per-user cast-warm state a NEW season replaces: scrub the prior portrait set (0051),
    reset the authoring give-up ledger (M1-10), and drop the cast pre-warm gate (0065 belt-and-
    suspenders — prewarm self-resets on seed change too). Each sub-step is independently fail-soft:
    one failing must never abort the others, and none of it may block the season start. Called from
    every season-reset route.

    ORW-1486 (PW6): a failed sub-step is tried again at once, up to RESET_STEP_ATTEMPTS. It is NOT put on the retry list: run later,
    each of these would wipe the new season's own state (its portraits, its failure ledger, its warm gate). Still failing, it is
    recorded gave-up-at-cap, naming the step."""
    from src import orwell_portraits, orwell_cast_authoring  # lazy: avoid an import cycle

    def _clear_failures(u):
        from src import enrichment_policy
        enrichment_policy.clear_failures(u)

    def _genesis_reset(u):
        from src import orwell_cast_genesis
        orwell_cast_genesis.reset_state(u)

    def _warm_ledger_clear(u):
        from src import orwell_warm_ledger
        orwell_warm_ledger.clear(u)

    steps = (
        ("scrub-portraits", orwell_portraits.scrub_user),            # a new season = a new cast: scrub the prior portrait set (0051)
        ("reset-attempts", orwell_cast_authoring.reset_attempts),    # M1-10: the authoring give-up ledger resets with the cast
        ("clear-failures", _clear_failures),                         # strict policy: the prior season's failure ledger
        ("genesis-reset", _genesis_reset),                           # 0116: the cast-genesis strict-failed latch
        ("authoring-latch", orwell_cast_authoring.clear_strict_failed),  # ORW-260: the deeper-backstory latch
        ("warm-ledger", _warm_ledger_clear),                         # ORW-1205: the durable warm + photo record of the last season
        ("warm-gate", reset),                                        # the per-season warm gate
    )
    for name, fn in steps:
        why = None
        for n in range(1, RESET_STEP_ATTEMPTS + 1):
            try:
                fn(user)
            except Exception as e:  # failsoft-ok: tried again at once below; recorded at the cap
                why = _why(e)
                logger.info("[prewarm] reset_user_season: %s failed (attempt %d): %s", name, n, why)
                continue
            if why is not None:
                _record("reset-" + name, f"fixed after {n} attempt(s); first failure: {why}", outcome=_log_rings().OUTCOME_FIXED,
                        user=user, corrected="retried-until-right", item=name)
            why = None
            break
        if why is not None:
            _record("reset-" + name, f"gave up after {RESET_STEP_ATTEMPTS} attempts: {why}; the prior season's value stands",
                    outcome=_log_rings().OUTCOME_GAVE_UP, user=user, corrected="prior-season-stands", item=name)


def _log_rings():
    from src import log_rings
    return log_rings


# ORW-1205: the move-in world snapshot captured during the interview: user key -> running | done | failed.
_WORLD: dict = {}


def start_world_capture(user: Optional[str]) -> None:
    """ORW-1205: capture the move-in world snapshot in the background, started with the cast warm at the casting
    interview's start (the prewarm-cast route). Idempotent per user per season."""
    k = _key(user)
    if _WORLD.get(k) in ("running", "done"):
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    _WORLD[k] = "running"

    async def _run():
        from src import orwell_zeitgeist
        # ORW-1486 (PW7): retried through the policy; still failing, listed (the season start's live capture stands in meanwhile).
        out = await RP.run_with_retry(lambda _note: orwell_zeitgeist.prefetch_capture(user), step="prewarm:world-capture",
                                      check=lambda r: None if isinstance(r, dict) and r.get("accepted") else "not-accepted",
                                      owner=user, item="season",
                                      defer=RP.Defer(kind=WORLD_KIND, owner=user, item="season", substitute="live-capture-at-start"))
        _WORLD[k] = "done" if out.ok else "failed"

    loop.create_task(_run())


def _start_pregame_producer(user: Optional[str]) -> None:
    """ORW-1212: the producer persona is deepened during the interview (it needs nothing from the cast) and held for
    season start. Idempotent; never raises."""
    try:
        from src import orwell_pregame_buffer
        orwell_pregame_buffer.start_producer(user)
    except Exception as e:  # failsoft-ok: season start deepens it live meanwhile; ORW-1486 (PW7): listed
        logger.info("[prewarm] producer persona buffer not started: %s", e)
        defer("producer-buffer", e, kind=BUFFER_KIND, user=user, item="producer", substitute="live-at-season-start")


def _habits_fetch(user: Optional[str], st: "_Warm"):
    async def _fetch():
        eng = st.deps.get("engine")
        if eng is None:
            from src import orwell_engine as eng
        res = await eng.pre_seed_cast(user=user)
        if _STATE.get(_key(user)) is not st or not isinstance(res, dict) or res.get("seed") != st.seed:
            return None  # another season took over
        return res.get("house") or []
    return _fetch


def _start_pregame_habits(user: Optional[str], st: "_Warm") -> None:
    """ORW-1212: once the cast is authored (and its post-pass done), the habits and house culture are made from the
    authored pre-game cards and held for season start. Idempotent; never raises."""
    try:
        from src import orwell_pregame_buffer
        orwell_pregame_buffer.start_habits_after(user, _habits_fetch(user, st))
    except Exception as e:  # failsoft-ok: season start does it live meanwhile; ORW-1486 (PW7): listed
        logger.info("[prewarm] habits buffer not started: %s", e)
        defer("habits-buffer", e, kind=BUFFER_KIND, user=user, item="habits", substitute="live-at-season-start")


def _card_done(card: dict) -> bool:
    """A houseguest whose deep authoring landed: the engine's `authored` flag, minus a genesis-only draft (ORW-438:
    genesis marks its draft biography authored too; the writer pass clears `biographyDraft`)."""
    return card.get("authored") is True and card.get("biographyDraft") is not True


def _identity_done(user: Optional[str], seed) -> bool:
    try:
        from src import orwell_cast_identity
        return bool(orwell_cast_identity.applied_for(user, seed))
    except Exception:  # failsoft-ok: unknown means "run it", the old behaviour
        return False


def _resume_from_engine(user: Optional[str], seed, cast: list) -> None:
    """ORW-1205: record the season in the durable warm ledger, and infer finished steps from the engine's own durable
    pre-game cast. Authoring only ever runs after genesis, house and identity (``_run_stages``), so a cast with any
    authored (or genesis-drafted) houseguest already has its skeleton, house and identity: they are never re-run for
    this season, even when the process died before the ledger write (or this record predates the ledger)."""
    try:
        from src import orwell_warm_ledger as L
        L.begin_season(user, seed)
        cards = [c for c in cast if isinstance(c, dict)]
        if any(_card_done(c) for c in cards):
            for step in L.STEPS:
                L.mark_step(user, seed, step)
        elif any(c.get("biographyDraft") is True or c.get("authored") is True for c in cards):
            L.mark_step(user, seed, L.GENESIS)  # genesis folds a draft biography (ORW-438) before any writer pass
    except Exception as e:  # failsoft-ok: best-effort (without the record the warm runs as before)
        logger.info("[prewarm] warm ledger not updated: %s", e)


# ── ORW-1205: casting counts as a live game for the updater ─────────────────────────────────
# The updater (deploy/orwell-live-game.sh) waits while a player is active. Background cast work (genesis, authoring,
# photos) runs with no player message for minutes, so it touches this marker (content-free; only its age is read).
ACTIVITY_MARKER = "cast-activity"
_ACTIVITY_MIN_GAP_S = 20.0
_LAST_ACTIVITY = {"at": 0.0}


def activity_marker_path():
    import os
    from src.constants import DATA_DIR
    return os.path.join(DATA_DIR, ACTIVITY_MARKER)


def _note_activity() -> None:
    import time
    now = time.time()
    if now - _LAST_ACTIVITY["at"] < _ACTIVITY_MIN_GAP_S:
        return
    _LAST_ACTIVITY["at"] = now
    try:
        p = activity_marker_path()
        with open(p, "a", encoding="utf-8"):
            pass
        import os
        os.utime(p, None)
    except Exception:  # failsoft-ok: observability (the updater then falls back to the chat signal)
        pass


def note_activity() -> None:
    """Public hook: any cast or photo work in progress (the portrait pipeline calls it per shot)."""
    _note_activity()


async def prewarm_cast(user: Optional[str] = None, *, engine=None, authoring=None, identity=None,
                       genesis=None, server_portraits: bool = True) -> dict:
    """AUTHOR WARM (earliest): pre-seed the cast in the engine, model-author its SKELETON (0116 genesis),
    AI-seed its descriptive identity (#544), then deeply author it in the background.

    Idempotent per user (a second call is a no-op that reports the in-flight warm). Releases the
    author-done gate when authoring finishes — success OR failure — so portrait warm never hangs.
    Returns ``{warmed, count, alreadyWarmed?, refused?}``.

    Pipeline order (0116): SKELETON → identity → author → shoot. The ``genesis`` dep (default: the real
    ``orwell_cast_genesis`` module) model-authors the whole cast skeleton FIRST — a PRE-GAME operation
    (``recordCastGenesis`` is refused once the season runs), so it rides THIS pre-warm during the casting
    interview. The ``identity`` dep (default: ``orwell_cast_identity``) then seeds the AI-driven cast
    identity before authoring, so the authored look + portraits read the engine-validated heritage. Both
    are injected for tests; a missing model makes each a silent no-op (the engine's deterministic floor
    stands byte-identically).
    """
    if engine is None:
        from src import orwell_engine as engine
    if authoring is None:
        from src import orwell_cast_authoring as authoring
    # Always poll the engine (the pre-seed is idempotent + cheap when already warmed) so the warm
    # state self-resets across seasons: a NEW season mints a NEW seed, and a seed change here triggers a
    # fresh author warm with a fresh gate — no per-route reset plumbing needed.
    # ORW-1486 (PW1): a failed pre-seed is retried through the policy (at once, then after growing jittered waits); still failing,
    # the warm is listed for the retry worker (it re-runs the whole warm), and it never blocks onboarding.
    out = await RP.run_with_retry(lambda _note: engine.pre_seed_cast(user=user), step="prewarm:pre-seed", owner=user,
                                  item="season", none_is_failure=False,
                                  defer=RP.Defer(kind=WARM_KIND, owner=user, item="season", substitute="no-warm-yet"))
    if not out.ok:
        logger.info("[prewarm] pre_seed_cast failed: %s", out.reason)
        # STRICT enrichment policy (owner directive 2026-07-11): the failed warm is LOUD — an ERROR +
        # an admin-visible ledger entry. Soft: the legacy info line only, byte-identical.
        try:
            from src import enrichment_policy
            if enrichment_policy.is_strict():
                enrichment_policy.record_failure(
                    user, "cast-prewarm", "the engine cast pre-seed failed", detail=str(out.reason))
        except Exception:  # failsoft-ok: the warm is already listed and recorded above
            pass
        return {"warmed": False, "count": 0}
    res = out.value
    if not isinstance(res, dict) or not res.get("warmed"):
        return {"warmed": False, "count": 0, "refused": (res or {}).get("refused")}
    seed = res.get("seed")
    _note_activity()
    _resume_from_engine(user, seed, res.get("house") or [])
    _start_pregame_producer(user)  # ORW-1212: held for season start, so the casting voice never changes mid-interview
    st = _state(user)
    if st.author_started and st.seed == seed:
        if st.ok or st.interview_over or not _warm_failed(user, st):
            return {"warmed": True, "alreadyWarmed": True, "count": len(st.prompts)}
        # A warm that FAILED (a provider 402, a timeout) is not a permanent no-op: this call restarts
        # it now instead of waiting out the backoff.
        _ensure_retry(user, st, immediate=True)
        return {"warmed": True, "restarted": True, "count": len(st.prompts)}
    if st.author_started and st.seed != seed:
        _cancel_retry(st)
        reset(user)  # a fresh cast (new season): drop the stale gate + prompts and re-warm
        st = _state(user)
    st.seed = seed
    st.prompts = res.get("portraitPrompts") or []
    cast = res.get("house") or []
    st.author_started = True
    st.deps = {"engine": engine, "authoring": authoring, "identity": identity, "genesis": genesis,
               "server_portraits": server_portraits}
    await _run_stages(user, st, seed, cast)
    return {"warmed": True, "count": len(st.prompts)}


# Backoff between self-healing attempts of a failed cast warm (seconds). The last value repeats until the
# warm succeeds or the interview ends; one loud admin alert is raised when the schedule is first exhausted.
_RETRY_BACKOFF_S = (10.0, 30.0, 90.0, 300.0)


def _warm_failed(user: Optional[str], st: "_Warm") -> bool:
    """Whether the cast warm for this user has ENDED in failure: the whole-cast authoring finished (success or not)
    and the strict failure latches (genesis, deeper backstories) say a required step did not land. Soft policy never
    latches, so a soft-policy warm is never retried (the floor is the legacy, accepted outcome there)."""
    if not st.author_done.is_set():
        return False  # still running
    for key in ("authoring", "genesis"):
        mod = st.deps.get(key)
        fn = getattr(mod, "strict_failed", None)
        if fn is None:
            continue
        try:
            if fn(user):
                return True
        except Exception:  # failsoft-ok: observability (a latch read must never break the warm)
            continue
    return False


def _jittered(base: float) -> float:
    """ORW-1486 (PW2): a backoff wait spread by the policy's jitter, so many warms never retry in lockstep."""
    return max(0.0, base * (1.0 + RP.JITTER_FRACTION * (2.0 * random.random() - 1.0)))


def _warm_landed(user: Optional[str], st: "_Warm") -> None:
    """A warm that had failed has now landed: close its retry-list item and record it fixed."""
    if RP.resolve(WARM_KIND, user, "season") or st.attempts:
        _record("warm-retry", f"the cast warm landed after {st.attempts} retr{'y' if st.attempts == 1 else 'ies'}",
                outcome=_log_rings().OUTCOME_FIXED, user=user, corrected="retried-until-right")


def _cancel_retry(st: "_Warm") -> None:
    task = st.retry_task
    st.retry_task = None
    if task is not None and not task.done():
        try:
            task.cancel()
        except Exception:  # pragma: no cover - defensive
            pass


def interview_ended(user: Optional[str] = None) -> None:
    """The casting interview is over (the engine committed the player): stop the backoff retries. From here the
    house-entry gate and the portrait queue own the rest."""
    st = _STATE.get(_key(user))
    if st is None:
        return
    st.interview_over = True
    _cancel_retry(st)


def _ensure_retry(user: Optional[str], st: "_Warm", *, immediate: bool = False) -> bool:
    """Make sure ONE retry loop is running for this warm; `immediate` skips the current backoff wait. Returns whether a
    loop is (now) running."""
    if st.interview_over or st.ok or not st.deps:
        return False
    task = st.retry_task
    if task is not None and not task.done():
        if immediate and st.kick is not None:
            st.kick.set()
        return True
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    st.kick = asyncio.Event()
    if immediate:
        st.kick.set()
    st.retry_task = loop.create_task(_retry_loop(user, st))
    # ORW-1486 (PW2): the failed warm is on the persisted list too, so a restart (which loses this in-memory loop) still retries it.
    defer("warm", "warm-failed", kind=WARM_KIND, user=user, substitute="warm-retry-loop")
    return True


async def _sleep_or_kick(st: "_Warm", delay: float) -> None:
    try:
        await asyncio.wait_for(st.kick.wait(), timeout=delay)
    except asyncio.TimeoutError:
        pass
    st.kick.clear()


async def _retry_loop(user: Optional[str], st: "_Warm") -> None:
    """Re-run a failed warm with backoff until it succeeds, the interview ends, or the warm is replaced (a new
    season). Never raises; never blocks other work (it is its own task)."""
    n = 0
    alerted = False
    try:
        while True:
            delay = 0.0 if (st.kick is not None and st.kick.is_set()) else _jittered(_RETRY_BACKOFF_S[min(n, len(_RETRY_BACKOFF_S) - 1)])
            await _sleep_or_kick(st, delay)
            if _STATE.get(_key(user)) is not st or st.interview_over or st.ok:
                return
            n += 1
            st.attempts += 1
            try:
                eng = st.deps["engine"]
                res = await eng.pre_seed_cast(user=user)
                if not isinstance(res, dict) or not res.get("warmed") or res.get("seed") != st.seed:
                    return  # a different season took over (or the engine refused): nothing of ours to heal
                cast = res.get("house") or []
                st.prompts = res.get("portraitPrompts") or st.prompts
                logger.info("[prewarm] cast warm retry %d for %s", st.attempts, _key(user))
                await _run_stages(user, st, st.seed, cast, retry=True)
                await st.author_done.wait()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # a retry attempt must never kill the loop; ORW-1486 (PW3): recorded, and the warm stays listed
                logger.info("[prewarm] cast warm retry failed: %s", e)
                st.author_done.set()
                _record("warm-retry", f"retry {st.attempts} raised {_why(e)}; the loop backs off and tries again",
                        outcome=_log_rings().OUTCOME_PENDING, user=user, corrected="warm-retry-loop")
            if not _warm_failed(user, st):
                st.ok = True
                _warm_landed(user, st)
                return
            if n >= len(_RETRY_BACKOFF_S) and not alerted:
                alerted = True
                try:
                    from src import enrichment_policy
                    enrichment_policy.record_failure(
                        user, "cast-prewarm", "the cast warm is still failing after repeated retries",
                        detail=f"{st.attempts} retries so far; it keeps retrying until the interview ends")
                except Exception:  # failsoft-ok: observability
                    pass
    finally:
        if st.retry_task is asyncio.current_task():
            st.retry_task = None


async def restart_warm(user: Optional[str] = None) -> dict:
    """Start (or hurry) the cast warm NOW: a finalize refusal calls this so nothing is left idle. Safe to call at any
    time; returns ``{restarted, reason?}``."""
    st = _STATE.get(_key(user))
    if st is None or not st.author_started or not st.deps:
        try:
            res = await prewarm_cast(user)
            return {"restarted": bool(res.get("warmed")), "fresh": True}
        except Exception as e:  # failsoft-ok: best-effort
            logger.info("[prewarm] restart_warm failed: %s", e)
            return {"restarted": False, "reason": "prewarm-failed"}
    if st.interview_over:
        st.interview_over = False  # the caller is still casting: the retries own the warm again
    st.ok = False
    if not st.author_done.is_set():
        return {"restarted": False, "reason": "still-running"}
    return {"restarted": _ensure_retry(user, st, immediate=True)}


def _start_portraits(user: Optional[str], st: "_Warm") -> None:
    """Server-owned portrait start: the portrait warm no longer hangs on one browser call. Idempotent and safe next to
    the browser's own call (the shots dedupe on the in-flight claim and the on-disk check)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    st.portraits_started = False  # a retried warm re-opens the gate for the faces its retry authored
    task = loop.create_task(warm_portraits(user))

    def _done(t):
        try:
            t.result()
        except Exception as e:  # pragma: no cover - defensive; ORW-1486 (PW5): the owed faces are listed
            logger.info("[prewarm] server portrait start failed: %s", e)
            defer("portrait-start", e, kind=PORTRAIT_KIND, user=user, substitute="no-photo-yet")

    task.add_done_callback(_done)


async def _run_stages(user: Optional[str], st: "_Warm", seed, cast: list, *, retry: bool = False) -> None:
    engine = st.deps["engine"]
    authoring = st.deps["authoring"]
    identity = st.deps.get("identity")
    genesis = st.deps.get("genesis")
    st.author_done.clear()

    # 0116 - model-authored cast GENESIS runs FIRST (skeleton BEFORE identity + depth): player-blind, a PRE-GAME
    # operation (recordCastGenesis is refused once the season runs), so it rides this pre-warm during the casting
    # interview. Best-effort + fail-soft: a failure latches the strict gate (the retry loop re-runs it). When it
    # committed a skeleton, RE-FETCH the warmed roster so identity + authoring read the committed ground truth.
    try:
        if genesis is None:
            from src import orwell_cast_genesis as genesis
            st.deps["genesis"] = genesis
        gres = await genesis.run_genesis(cast, seed, user)
        if isinstance(gres, dict) and gres.get("committed"):
            again = await engine.pre_seed_cast(user=user)
            if isinstance(again, dict) and again.get("house"):
                cast = again.get("house") or cast
                st.prompts = again.get("portraitPrompts") or st.prompts
    except Exception as e:  # genesis must never block onboarding; ORW-1486 (PW4): listed
        logger.info("[prewarm] cast-genesis skipped: %s", e)
        defer("genesis", e, kind=STAGE_KIND, user=user, item="genesis", substitute="engine-skeleton")

    # ORW-509 - the season's HOUSE is authored at this same setup moment (one bounded call from the season brief);
    # a refusal leaves the plain room labels. Fail-soft, never blocks onboarding.
    try:
        from src import orwell_house_authoring
        await orwell_house_authoring.run_house(seed, user)
    except Exception as e:  # failsoft-ok: the plain room labels stand; ORW-1486 (PW4): listed
        logger.info("[prewarm] house authoring skipped: %s", e)
        defer("house", e, kind=STAGE_KIND, user=user, item="house", substitute="plain-room-labels")

    # #544 - the AI-driven IDENTITY seed runs BEFORE deep authoring, so authoring reads the engine-validated
    # heritage. Best-effort + fail-soft; once applied it is not repeated by a retry.
    if not st.identity_applied and _identity_done(user, seed):
        st.identity_applied = True  # ORW-1205: applied before a restart for this same season: never re-run
    if not st.identity_applied:
        try:
            if identity is None:
                from src import orwell_cast_identity as identity
                st.deps["identity"] = identity
            import inspect
            _takes_seed = "seed" in inspect.signature(identity.run_identity).parameters  # an injected dependency may not take the season seed
            applied = await (identity.run_identity(cast, user, seed=seed) if _takes_seed else identity.run_identity(cast, user))
            if applied:
                st.identity_applied = True
                again = await engine.pre_seed_cast(user=user)
                if isinstance(again, dict) and again.get("house"):
                    cast = again.get("house") or cast
                    st.prompts = again.get("portraitPrompts") or st.prompts
        except Exception as e:  # identity seeding must never block onboarding; ORW-1486 (PW4): listed
            logger.info("[prewarm] cast-identity seed skipped: %s", e)
            defer("identity", e, kind=STAGE_KIND, user=user, item="identity", substitute="engine-identity-deal")

    # Pre-create a per-NPC gate for every houseguest that has a portrait prompt (#7), so portrait warm can wait on
    # the SAME Event objects the authoring callback sets - even if authoring is slow to start.
    for entry in st.prompts:
        hid = _prompt_id(entry)
        if hid:
            st.npc_event(hid)

    def _on_authored(hid: str) -> None:
        # THIS NPC's write-back landed -> open its gate so its portrait shoots now (never before).
        _note_activity()
        st.npc_event(str(hid)).set()

    def _on_done() -> None:
        # Whole-cast authoring finished (success OR failure): release the fallback gate. ADR 0013 - never force-open
        # a per-NPC gate that never fired: an NPC the model could not author gets NO photo until its authoring lands.
        _note_activity()
        st.author_done.set()
        if _STATE.get(_key(user)) is not st:
            return
        if _warm_failed(user, st):
            _ensure_retry(user, st)  # self-healing: retry with backoff until it lands or the interview ends
        else:
            st.ok = True
            _warm_landed(user, st)
            _start_pregame_habits(user, st)  # ORW-1212: the habits and house culture, from the finished cards
        if st.deps.get("server_portraits", True):
            _start_portraits(user, st)  # the server owns the portrait start (the browser call is a harmless duplicate)

    # A retry re-authors only the houseguests still on the floor (a partial run is never redone from zero).
    todo = cast
    pending = [c for c in cast if isinstance(c, dict) and not _card_done(c)]
    if retry:
        todo = pending or cast
    elif len(pending) < len(cast):
        # ORW-1205: a warm resumed after a restart. The engine kept every profile already written back (durable
        # pre-game state), so only the unfinished houseguests are authored; the finished ones open their photo gate
        # now (their stored photo matches their unchanged look, so nothing is shot again).
        for c in cast:
            if isinstance(c, dict) and _card_done(c) and c.get("id"):
                st.npc_event(str(c["id"])).set()
        logger.info("[prewarm] resuming the cast warm for %s: %d of %d houseguest(s) already authored",
                    _key(user), len(cast) - len(pending), len(cast))
        if not pending:
            _on_done()
            return
        todo = pending
    # T0-6: thread the season `seed` so the FacetLedger mints.
    authoring.kickoff_authoring(todo, user, then=_on_done, on_authored=_on_authored, seed=seed)

async def warm_next_season(user: Optional[str] = None, *, engine=None, authoring=None) -> dict:
    """The REAL mid-season next-season warm (the engine now supports it directly).

    Calls the engine's ``preSeedNextSeason`` — which warms the NEXT season's cast off a NEW seed into a
    per-user HOLDING STORE that survives the cutover rotation, WITHOUT touching the active season — then
    deeply authors the held cast in the BACKGROUND. The authoring write-back is routed through
    ``pre_seed_next_season(profile=…)`` so each profile lands on the HOLDING store, never the live cast
    (mid-season, ``record_cast_profile`` would author the running house — the wrong cast). Releases the
    SAME per-season author-done gate Phase-2 portrait warm (at the next-season confirm) gates off, exactly
    as the startup warm gates portraits off cast authoring.

    Best-effort, idempotent, fail-soft. No model/provider ⇒ the engine still warms the deterministic
    floor (the cast is warmed); authoring simply no-ops and the gate releases on the seeded store.
    Returns ``{warmed, count, refused?}``."""
    if engine is None:
        from src import orwell_engine as engine
    if authoring is None:
        from src import orwell_cast_authoring as authoring
    # ORW-1486 (PW7): retried through the policy; still failing, listed (the finale is never disturbed either way).
    out = await RP.run_with_retry(lambda _note: engine.pre_seed_next_season(user=user), step="prewarm:next-season-pre-seed",
                                  owner=user, item="next-season", none_is_failure=False,
                                  defer=RP.Defer(kind=NEXT_KIND, owner=user, item="next-season", substitute="warm-at-cutover"))
    if not out.ok:
        logger.info("[prewarm] pre_seed_next_season failed: %s", out.reason)
        # STRICT enrichment policy: loud + ledgered (the finale is never disturbed either way).
        try:
            from src import enrichment_policy
            if enrichment_policy.is_strict():
                enrichment_policy.record_failure(
                    user, "cast-prewarm", "the engine next-season pre-seed failed", detail=str(out.reason))
        except Exception:  # failsoft-ok: already listed and recorded above
            pass
        return {"warmed": False, "count": 0}
    res = out.value
    if not isinstance(res, dict) or not res.get("warmed"):
        return {"warmed": False, "count": 0, "refused": (res or {}).get("refused")}

    seed = res.get("seed")
    st = _state(user)
    # A NEW next-season seed: drop any stale per-season gate/prompts and warm afresh (the next season's
    # cast differs from the one we just left). An identical seed already armed ⇒ idempotent no-op.
    if st.author_started and st.seed == seed:
        return {"warmed": True, "alreadyWarmed": True, "count": len(st.prompts)}
    if st.author_started and st.seed != seed:
        reset(user)
        st = _state(user)
    st.seed = seed
    st.prompts = res.get("portraitPrompts") or []
    cast = res.get("house") or []
    st.author_started = True
    for entry in st.prompts:
        hid = _prompt_id(entry)
        if hid:
            st.npc_event(hid)

    def _on_authored(hid: str) -> None:
        st.npc_event(str(hid)).set()

    def _on_done() -> None:
        # ADR 0013 — release the whole-cast gate ONLY; never force-open an un-authored NPC's gate
        # (no photo without model authoring — the backfill shoots it once authoring lands).
        st.author_done.set()

    # The next-season authoring write-back sink: route each authored profile through
    # `pre_seed_next_season(profile=…)` so it lands on the HOLDING store (NOT the live `record_cast_profile`
    # path, which mid-season would author the running house).
    async def _write_next_season(profile: dict) -> dict:
        res = await engine.pre_seed_next_season(profile=profile, user=user)
        # The engine wraps the write-back outcome: `{warmed, seed, house, ..., authored: {accepted, reason?}}`.
        # The authoring loop reads the write-back result shape (`accepted` / `reason`) at the TOP level, so
        # hand it the `authored` outcome — else every accepted write reads as "not accepted" (ORW-1756).
        if isinstance(res, dict) and isinstance(res.get("authored"), dict):
            return res["authored"]
        why = (res.get("refused") if isinstance(res, dict) else None) or "no-authored-result"
        return {"accepted": False, "reason": str(why)}

    authoring.kickoff_authoring(cast, user, then=_on_done, on_authored=_on_authored,
                                write=_write_next_season, seed=seed)
    return {"warmed": True, "count": len(st.prompts)}


def prewarm_next_season(user: Optional[str] = None, *, engine=None, authoring=None) -> dict:
    """PHASE 1 — next-season char-data warm, triggered when the CURRENT season's FINALE DAY begins.

    Fires the REAL mid-season warm (`warm_next_season`) as a best-effort, idempotent, fail-soft BACKGROUND
    task: the engine warms the NEXT season's cast off a NEW seed into a per-user HOLDING STORE that
    survives the cutover, the FE deeply authors it in the background (write-back onto the holding store),
    and the per-season author-done gate Phase-2 portraits read is populated — landing the deep cast data
    truly IN ADVANCE of when it's needed. Images are a SEPARATE Phase-2 warm fired at the next-season
    confirm, gated off this one.

    Idempotent per user: a second finale-day call while a warm task is in flight is a no-op. The held
    cast lives at the ENGINE registry level (it survives the sandbox rotation) + a durable mirror, so the
    cutover adopts it even across an engine restart — no FE poll-until-the-sandbox-frees-up is needed any
    longer. No model/provider ⇒ the engine still warms the deterministic floor. Returns ``{armed}``."""
    if engine is None:
        from src import orwell_engine as engine
    if authoring is None:
        from src import orwell_cast_authoring as authoring
    k = _key(user)
    existing = _NEXT_SEASON_TASKS.get(k)
    if existing is not None and not existing.done():
        return {"armed": True, "alreadyArmed": True}

    async def _runner():
        try:
            await warm_next_season(user, engine=engine, authoring=authoring)
        except asyncio.CancelledError:  # a global reset / explicit cancel tore the warm down
            raise
        except Exception as e:  # pragma: no cover - defensive; warm_next_season already swallows. ORW-1486 (PW7): listed
            logger.info("[prewarm] next-season warm runner failed: %s", e)
            defer("next-season-warm", e, kind=NEXT_KIND, user=user, item="next-season", substitute="warm-at-cutover")
        finally:
            # Self-deregister so a later finale (a future season) can arm a fresh warm.
            if _NEXT_SEASON_TASKS.get(k) is task_ref[0]:
                _NEXT_SEASON_TASKS.pop(k, None)

    task_ref: list = [None]
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        # No RUNNING loop (a sync caller / a test driving the loop itself via run_until_complete).
        try:
            loop = asyncio.get_event_loop()
        except Exception:
            return {"armed": False, "reason": "no-loop"}
    task = loop.create_task(_runner())
    task_ref[0] = task
    _NEXT_SEASON_TASKS[k] = task
    return {"armed": True}


async def warm_portraits(user: Optional[str] = None, *, portraits=None,
                         timeout: float = _AUTHOR_WARM_TIMEOUT) -> dict:
    """PORTRAIT WARM (held until the first interview turn): generate the cast portraits in the background
    — but ONLY after author warm has fully finished. A fully warmed authorship before any photo, ever.

    Idempotent per user. If no author warm ran (no model at casting open), declines so it never shoots
    from a thin store — ``createCharacter``'s fallback owns portraits in that case. Returns ``{started}``.
    """
    st = _state(user)
    if st.portraits_started:
        return {"started": True, "alreadyStarted": True}
    if not st.author_started:
        return {"started": False, "reason": "author-warm-not-started"}
    if portraits is None:
        from src import orwell_portraits as portraits
    st.portraits_started = True

    async def _shoot_one(entry, gate: asyncio.Event) -> None:
        # ADR 0013 — a face shoots ONLY when its houseguest is actually MODEL-AUTHORED (its own gate
        # fires via _on_authored). If whole-cast authoring ends without THIS NPC authored, do NOT
        # shoot: a seeded/un-authored identity must never get a photo (it would mismatch the real,
        # authored text later). No photo now; the portrait backfill shoots it if/when authoring lands.
        if gate is st.author_done:
            # An id-less prompt has no per-NPC authoring signal — keep the whole-cast gate, but a pure
            # timeout (a total authoring hang) is still NO photo, never a mismatched one.
            try:
                await asyncio.wait_for(gate.wait(), timeout=timeout)
            except asyncio.TimeoutError:  # ORW-1486 (PW5): no photo now (never a mismatched one); the face is listed
                defer("portrait-gate", "author-gate-timeout", kind=PORTRAIT_KIND, user=user, substitute="no-photo-yet")
                return
            portraits.kickoff_generation([entry], user)
            return
        # Per-NPC: race THIS NPC's authoring gate against whole-cast-done; shoot ONLY if it authored.
        done_wait = asyncio.ensure_future(st.author_done.wait())
        mine_wait = asyncio.ensure_future(gate.wait())
        try:
            await asyncio.wait({done_wait, mine_wait}, timeout=timeout,
                               return_when=asyncio.FIRST_COMPLETED)
        finally:
            done_wait.cancel()
            mine_wait.cancel()
        if gate.is_set():
            # 2026-07-13 (the stale-snapshot fix): shoot from the LIVE store, not the entry captured
            # at pre-seed time. The gate fires only after THIS NPC's authoring write-back landed —
            # which MUTATED the store (richer physical facet, vocation, identity), so the captured
            # prompt predates the identity the face must match. `kickoff_authored_reshoot` re-fetches
            # the CURRENT prompt via `getPortraitPrompt` (which pre-game serves the warmed pre-seed
            # store) and shoots from that — ADR 0013's "photos always match authored identities" now
            # holds for the prompt CONTENT, not just the shoot ORDER.
            portraits.kickoff_authored_reshoot(_prompt_id(entry), user)
        elif not st.author_done.is_set():
            # ORW-1486 (PW5): the gate timed out (a hang), not a finished cast: no photo now (ADR 0013), and the face is listed so the
            # retry worker shoots it once its authoring lands. A finished cast without THIS NPC authored is the unauthored-card retry's.
            defer("portrait-gate", "author-gate-timeout", kind=PORTRAIT_KIND, user=user, item=str(_prompt_id(entry) or "season"),
                  substitute="no-photo-yet")
        # else: whole-cast done without THIS NPC authored — intentionally NO photo (ADR 0013).

    async def _run() -> None:
        tasks = []
        for entry in st.prompts:
            hid = _prompt_id(entry)
            # A prompt with a known houseguest waits on that NPC's gate; an id-less prompt (no per-NPC
            # signal possible) falls back to the whole-cast gate so it still shoots once authoring ends.
            gate = st.npc_event(hid) if hid else st.author_done
            tasks.append(asyncio.create_task(_shoot_one(entry, gate)))
        if tasks:
            await asyncio.gather(*tasks)

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_run())
    except RuntimeError:  # pragma: no cover - non-async callers (tests await _run via the loop)
        __import__("src.llm_core", fromlist=["run_isolated"]).run_isolated(_run())
    return {"started": True}


def next_season_armed(user: Optional[str] = None) -> bool:
    """Whether a finale-day next-season char-data warm poll is currently armed for this user."""
    task = _NEXT_SEASON_TASKS.get(_key(user))
    return task is not None and not task.done()


def warm_state(user: Optional[str] = None) -> dict:
    """Vault-free introspection for tests / health: whether author + portrait warm have started and
    whether authoring has finished, plus whether a finale-day next-season warm is armed. No cast
    content crosses — counts and flags only."""
    armed = next_season_armed(user)
    st = _STATE.get(_key(user))
    if st is None:
        return {"authorStarted": False, "portraitsStarted": False, "authorDone": False,
                "promptCount": 0, "nextSeasonArmed": armed}
    return {
        "authorStarted": st.author_started,
        "portraitsStarted": st.portraits_started,
        "authorDone": st.author_done.is_set(),
        "promptCount": len(st.prompts),
        "nextSeasonArmed": armed,
    }


def cast_progress(user: Optional[str] = None, *, portraits=None) -> dict:
    """The honest, counts-only progress of the cast behind the casting interview, for the front-end cue: what is
    ready and what is being made. No cast content crosses. ``phase``: ``none`` (no warm), ``authoring``,
    ``retrying`` (a step failed and is being tried again), ``faces`` (profiles done, screen-test photos in
    progress), ``ready`` (everything is in hand)."""
    st = _STATE.get(_key(user))
    if st is None or not st.author_started:
        return {"phase": "none"}
    if portraits is None:
        from src import orwell_portraits as portraits
    ids = [h for h in (_prompt_id(e) for e in st.prompts) if h]
    total = len(ids)
    authored = sum(1 for h in ids if st.npc_authored.get(h) is not None and st.npc_authored[h].is_set())
    # ORW-1454: cards written so far in the running authoring pass (on_authored fires only after the whole-cast passes)
    try:
        _w = st.deps.get("authoring") if isinstance(st.deps, dict) else None
        _w = _w.cards_written(user) if _w is not None and hasattr(_w, "cards_written") else set()
    except Exception:  # failsoft-ok: observability
        _w = set()
    written = sum(1 for h in ids if h in _w or (st.npc_authored.get(h) is not None and st.npc_authored[h].is_set()))
    faces = 0
    for h in ids:
        try:
            if portraits.portrait_file(user, h) is not None:
                faces += 1
        except Exception:  # failsoft-ok: observability (a read hiccup counts as not ready)
            pass
    # ORW-1770: with photos switched off by configuration no face is owed, so the photos stage can never stay pending.
    photos_off = False
    try:
        photos_off = bool(portraits.image_generation_switched_off(user))
    except Exception:  # failsoft-ok: observability (an unreadable switch leaves the photos stage as counted)
        pass
    if not st.author_done.is_set():
        phase = "authoring"
    elif _warm_failed(user, st):
        phase = "retrying"
    elif total and (faces >= total or photos_off):
        phase = "ready"
    else:
        phase = "faces"
    out = {"phase": phase, "authored": authored, "written": written, "faces": faces, "total": total, "attempts": st.attempts}
    try:
        out["facesRetrying"] = len(portraits.face_retry_pending(user))
    except Exception:  # failsoft-ok: observability
        pass
    if photos_off:
        out["photosOff"] = True  # ORW-1770: the status feed must not claim photos were taken
    out["readiness"] = _readiness(user, st, phase, authored, faces, total, written, photos_owed=not photos_off)
    return out


# ORW-1205: the named stage the casting status shows while move-in work is pending, in pipeline order.
READINESS_STAGES = ("cast", "profiles", "checking", "photos", "world", "persona", "habits", "ready")


def _readiness(user: Optional[str], st: "_Warm", phase: str, authored: int, faces: int, total: int,
               written: Optional[int] = None, photos_owed: bool = True) -> dict:
    """``{stage, done, total, pending}``: the first unfinished move-in stage and its own counts. ``cast`` is the
    skeleton, house and identity (steps of 3); ``profiles`` the deep authoring and ``photos`` the cast photos (per
    houseguest); ``world`` the move-in snapshot (1 item); ORW-1212: ``persona`` the producer persona (1 item) and
    ``habits`` the NPC habits plus the house culture (one per houseguest, plus one), both held for season start.
    ``pending`` lists every stage still running. ORW-1454: ``profiles`` counts each card as it is written (``written``), and
    once every card is written but the whole-cast passes still run, the stage is ``checking`` (no count)."""
    written = authored if written is None else max(written, authored)
    pending = []
    steps_done = 0
    try:
        from src import orwell_warm_ledger as L
        steps_done = sum(1 for s in L.STEPS if L.step_done(user, st.seed, s))
    except Exception:  # failsoft-ok: observability
        pass
    if not st.author_done.is_set() and written == 0 and steps_done < 3:
        pending.append(("cast", steps_done, 3))
    if total and (not st.author_done.is_set() or phase == "retrying") and authored < total:
        if written < total:
            pending.append(("profiles", min(written, total), total))
        else:
            pending.append(("checking", 0, 0))  # every card is written; the whole-cast passes (de-duplication, believability) run
    if total and faces < total and photos_owed:
        pending.append(("photos", faces, total))
    if _WORLD.get(_key(user)) == "running":
        pending.append(("world", 0, 1))
    try:  # ORW-1212: the producer persona (1) and the habits + house culture (one per houseguest, plus one)
        from src import orwell_pregame_buffer
        pending.extend(orwell_pregame_buffer.pending(user, total))
    except Exception:  # failsoft-ok: observability
        pass
    if not pending:
        return {"stage": "ready", "done": total, "total": total, "pending": []}
    stage, done, tot = pending[0]
    return {"stage": stage, "done": done, "total": tot, "pending": [p[0] for p in pending]}


async def ensure_ready(user: Optional[str] = None) -> dict:
    """ORW-1205: the interview's final step checks move-in readiness. Anything not finished is made to run now (a
    warm that never started or failed is restarted, an idle portrait warm is started) and the named stage is
    returned, so the casting status can show it while it finishes. Never raises; never blocks on the work itself."""
    try:
        st = _STATE.get(_key(user))
        if st is None or not st.author_started:
            return {"stage": "none", "done": 0, "total": 0, "pending": []}  # no warm ran: createCharacter's own path owns the cast
        else:
            if _warm_failed(user, st):
                _ensure_retry(user, st, immediate=True)
            if st.author_done.is_set() and not st.portraits_started:
                await warm_portraits(user)
            _start_pregame_producer(user)  # ORW-1212: idempotent; a job lost to a restart is resumed here at the latest
        prog = cast_progress(user)
        r = prog.get("readiness") or {"stage": prog.get("phase", "none"), "done": 0, "total": 0, "pending": []}
        if r.get("stage") != "ready":
            logger.info("[prewarm] casting finished with move-in work pending for %s: %s %s/%s (pending %s)",
                        _key(user), r.get("stage"), r.get("done"), r.get("total"), ",".join(r.get("pending") or []))
        return r
    except Exception as e:  # failsoft-ok: the check must never break the finalize
        logger.info("[prewarm] readiness check failed: %s", e)
        return {"stage": "unknown", "done": 0, "total": 0, "pending": []}


# -- ORW-1486: the retry-list handlers ---------------------------------------------------------------------------------------------------

async def _game_started(owner) -> bool:
    from src import orwell_engine
    state = await orwell_engine.get_game_state(user=owner)
    return isinstance(state, dict) and state.get("started") is True


async def _redo_warm(owner, item, payload) -> None:
    """PW1-PW3: the cast warm. Done once a warm for this season has landed; a started season no longer needs it."""
    if await _game_started(owner):
        raise RP.Obsolete()
    st = _STATE.get(_key(owner))
    if st is not None and st.ok:
        return
    if st is not None and st.author_started and not st.author_done.is_set():
        raise RP.RetryFailure("still-running")
    await restart_warm(owner)
    st = _STATE.get(_key(owner))
    if st is not None and st.ok:
        return
    raise RP.RetryFailure("warm-restarted")  # the next attempt sees how it ended


async def _redo_stage(owner, item, payload) -> None:
    """PW4: one warm stage for the current pre-game cast (each is idempotent per season)."""
    if await _game_started(owner):
        raise RP.Obsolete()
    from src import orwell_engine
    res = await orwell_engine.pre_seed_cast(user=owner)
    if not isinstance(res, dict) or not res.get("warmed"):
        raise RP.RetryFailure("no-pre-game-cast")
    seed, cast = res.get("seed"), res.get("house") or []
    if item == "genesis":
        from src import orwell_cast_genesis
        await orwell_cast_genesis.run_genesis(cast, seed, owner)
    elif item == "house":
        from src import orwell_house_authoring
        r = await orwell_house_authoring.run_house(seed, owner)
        if not (isinstance(r, dict) and (r.get("accepted") or r.get("reason") == "already-ran")):
            raise RP.RetryFailure("house-not-accepted")
    elif item == "identity":
        from src import orwell_cast_identity
        if not orwell_cast_identity.applied_for(owner, seed) and not await orwell_cast_identity.run_identity(cast, owner, seed=seed):
            raise RP.RetryFailure("identity-not-applied")
    else:
        raise RP.Obsolete()


async def _redo_world(owner, item, payload) -> None:
    """PW7: the move-in world snapshot (the season start captures it live once the season runs)."""
    if await _game_started(owner):
        raise RP.Obsolete()
    from src import orwell_zeitgeist
    r = await orwell_zeitgeist.prefetch_capture(owner)
    if not (isinstance(r, dict) and r.get("accepted")):
        raise RP.RetryFailure("not-accepted")
    _WORLD[_key(owner)] = "done"


async def _redo_buffer(owner, item, payload) -> None:
    """PW7: a pre-game buffer job that did not start (the season start does it live once the season runs)."""
    if await _game_started(owner):
        raise RP.Obsolete()
    if item == "producer":
        from src import orwell_pregame_buffer
        orwell_pregame_buffer.start_producer(owner)
    elif item == "habits":
        st = _STATE.get(_key(owner))
        if st is None or not st.ok:
            raise RP.RetryFailure("cast-not-warm")
        from src import orwell_pregame_buffer
        orwell_pregame_buffer.start_habits_after(owner, _habits_fetch(owner, st))
    else:
        raise RP.Obsolete()


async def _redo_next_season(owner, item, payload) -> None:
    """PW7: the finale-day next-season warm."""
    r = await warm_next_season(owner)
    if isinstance(r, dict) and r.get("warmed"):
        return
    if isinstance(r, dict) and r.get("refused"):
        raise RP.Obsolete()  # the engine no longer offers a next season to warm (the cutover happened, or the finale is not on)
    raise RP.RetryFailure("not-warmed")


async def _redo_portraits(owner, item, payload) -> None:
    """PW5, PW8, RT1-RT3: the faces of authored houseguests still not shot. The backfill holds an un-authored face back (ADR 0013), so
    this is right once every AUTHORED houseguest has a face; a card still unauthored is the unauthored-card retry's."""
    from src import orwell_engine, orwell_portraits, orwell_cast_authoring
    from routes.orwell_routes import roster_cards
    state = await orwell_engine.get_game_state(user=owner)
    if not isinstance(state, dict) or state.get("started") is False:
        if not await _pregame_faces_owed(owner):
            raise RP.Obsolete()
        raise RP.RetryFailure("pre-game-faces-owed")
    cards = roster_cards(state, owner)
    unauthored = set(orwell_cast_authoring.unauthored_ids(owner, cards))
    missing = [h for h in orwell_portraits.missing_portrait_ids(owner, cards) if h not in unauthored]
    if not missing:
        return
    await orwell_portraits.backfill_missing(missing, owner)
    if [h for h in orwell_portraits.missing_portrait_ids(owner, cards) if h not in unauthored]:
        raise RP.RetryFailure("faces-missing")


async def _pregame_faces_owed(owner) -> bool:
    """Before the season starts, the warm owns the faces: re-open its portrait start once the cast warm has landed."""
    st = _STATE.get(_key(owner))
    if st is None or not st.author_started:
        return False
    if st.ok:
        st.portraits_started = False
        await warm_portraits(owner)
    return not st.ok


def _register_retry_handlers() -> None:
    RP.register_handler(WARM_KIND, _redo_warm)
    RP.register_handler(STAGE_KIND, _redo_stage)
    RP.register_handler(WORLD_KIND, _redo_world)
    RP.register_handler(BUFFER_KIND, _redo_buffer)
    RP.register_handler(NEXT_KIND, _redo_next_season)
    RP.register_handler(PORTRAIT_KIND, _redo_portraits)


_register_retry_handlers()
