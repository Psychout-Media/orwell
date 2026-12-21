"""Feature 0065 (Part D) — the per-turn LLM↔engine sync/divergence ledger.

The 0065 spine makes the *closed set* (facts, outcomes, bookkeeping) rigorously synced
between the narration LLM and the deterministic engine. Part D is its **observability**
slice: a single, structured, per-turn record of *what the harness did to keep things
synced* — so "I have to debug the harness a lot" stops meaning grepping scattered ad-hoc
``logger.info`` lines.

Each turn produces one entry::

    { turnId, session, beatSeqBefore, beatSeqAfter, toolsCalled, nudgesFired,
      autoBackfills, desyncDetected, staleRejections, idempotencyHits }

Dedup decision vs. PR #406 (REQUIRED by the spec) — SIBLING, not an extension
--------------------------------------------------------------------------------
PR #406 shipped ``src/llm_trace.py`` + the ``log_rings.LLMIO`` ring: a **full LLM I/O
trace** — every model call recorded with the *full request* (system prompt + every
message + tool schemas + sampling params) and the *full response* (assistant text +
reasoning + tool calls + usage). It is:

  * **payload-bearing** (it exists precisely to capture prompt/response *bodies*),
  * **global / not user-scoped** (one ``data/llm-io.jsonl`` archive + one in-memory ring,
    keyed by call, with horizon-days retention + a "Trim now" button), and
  * **per model-call**, not per game turn.

This ledger is deliberately the **inverse**: it is **Vault-free and body-free by
construction** (ids / counts / event NAMES / small booleans only — *never* a message
body, narration, casting answer, or any engine secret), it is **per-``_current_user``
scoped and isolated** (one user can never read another's entries), and it aggregates at
the **turn** grain (counts of nudges / back-fills / stale rejections, the beatSeq
before→after). Folding turn-grain closed-set counters into #406's full-payload,
global, retention-governed archive would either (a) dilute that archive's "everything
in/out of the LLM" purpose, or (b) require re-introducing user scoping and a body-free
discipline that #406 explicitly does not have. So the non-duplicative path is a
**small sibling store** that mirrors the existing per-user FE stores
(``orwell_seasons.py`` / ``orwell_layout.py`` — a bounded JSON map in ``DATA_DIR``,
atomically written, ``_current_user``-keyed) and emits **one structured ``[orwell]``
log line per turn** through the project logger (which the #406 ``log_rings.LIVE`` root
handler already taps for the admin viewer — so the turn line is visible there *without*
this module ever touching #406's payload archive).

Boundaries
----------
  * **Vault-free by construction (hard invariant).** ``record_turn`` coerces every input
    to a small scalar / id / name and drops anything else; no free-form text field is
    ever stored. The closed-set counters carry no game secret.
  * **Bounded.** Per-user retention is a ring (drop oldest beyond the cap).
  * **Per-user isolated.** Entries live under the user's key; ``get_recent`` answers only
    that user's slice.
  * **Logging must never hurt the app.** The recorder swallows its own errors.
"""

from __future__ import annotations
import itertools

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Iterable

from core.atomic_io import atomic_write_json
from src.constants import DATA_DIR

logger = logging.getLogger(__name__)

# A small JSON map {username: [entry, ...]}. Mirrors orwell_seasons / orwell_layout: a
# bounded, human-readable blob in the data dir, atomically written. The factory-reset
# scrub of ``data/`` takes it back to empty.
LEDGER_PATH = Path(DATA_DIR) / "orwell_sync_ledger.json"

_LOCK = threading.Lock()
#: ORW-1594: the ledger FILE has its own lock. `_LOCK` guards only the in-memory maps and is taken on the event loop (`turn_open` from the background
#: portrait / card-repair ticks); a read or atomic rewrite of the file under `_LOCK` made one slow disk freeze the whole front end (dev 12-10: 10 to 135 s
#: loop stalls held by `turn_open`). File I/O happens under `_FILE_LOCK` only, and never while `_LOCK` is held.
_FILE_LOCK = threading.Lock()

# Bounded retention: keep at most this many turn entries PER USER (drop oldest).
_MAX_PER_USER = 200

# Defence in depth on the name/id fields a turn may carry. Tool / event names are short
# identifiers; a pathological client can never write a body through them.
_MAX_NAMES = 64
_MAX_NAME_LEN = 80

# The exact field set an entry may hold. NOTHING outside this is ever persisted — the
# Vault-free guarantee is structural, not a matter of careful callers.
_INT_FIELDS = (
    "beatSeqBefore",
    "beatSeqAfter",
    "nudgesFired",
    "autoBackfills",
    "staleRejections",
    "idempotencyHits",
)
_BOOL_FIELDS = ("desyncDetected",)
_ID_FIELDS = ("turnId", "session")  # short identifiers (never a body)
_NAME_LIST_FIELDS = ("toolsCalled",)  # lists of tool/event NAMES only
_NAME_MAP_FIELDS = ("beltsFired",)  # {beltName: count} maps — names + small ints only

# ── Belt-fire telemetry (product gap #3 — docs/design/undercall-seam-structural.md §5) ──
# Every FE guardrail belt that error-corrects a model under-call calls `note_belt_fire`
# when it FIRES. Fires buffer in memory per user and are drained into the next
# `record_turn` entry's `beltsFired` map, so playtests can MEASURE belt reliance
# (`get_belt_totals`) instead of feeling it. Belt names are short FE-authored tokens
# (the registry lives in the design doc); the same coercion floor applies — a body can
# never pass through a belt name.
_PENDING_BELTS: dict[str, dict[str, int]] = {}

# ── T0-4 (telemetry + probe arm): ATTEMPT-counted forced-tool_choice outcome telemetry ──
# The success-gated `beltsFired["forced-tool-choice:<tool>"]` counter above answers "how many
# forced calls landed" but is BLIND to the denominator — a live playtest logged 20 forced
# selections against only 7 honored belt-fires, and the ledger had no record of the other 13 at
# all (an ATTEMPT the model ignored left no trace anywhere). This is an ADDITIVE dimension, not a
# redefinition: `note_belt_fire` / `beltsFired` / `get_belt_totals` keep their existing
# success-gated contract (a count still means an APPLIED correction) — `note_forced_choice` /
# `forcedChoice` / `get_forced_choice_totals` are a SIBLING counter recording every attempt with
# its outcome (honored | ignored), so `attempted = honored + ignored` is always visible. Same
# Vault-free floor: tool NAMES + small ints only, never a body.
_PENDING_FORCED: dict[str, dict[str, dict[str, int]]] = {}
_MAX_FORCED_TOOLS = 32

# ── S6b (#1599 item 3): count ALL StaleBeatErrors + a beat-continuity dropped-fold check ──
# Today only the advance path's `_handle_stale_beat` bumped a process-global counter that the agent
# loop folded into the turn's `staleRejections`. A `recordInteraction` fold that got dropped on a
# double stale-409 (the A-S3 latent) reconciled OUTSIDE that window, so its ledger row showed
# `staleRejections:0` even though the board had moved 46 beats under it — a lost consequence fold
# that was completely invisible. `note_stale_rejection` gives EVERY stale-handling path (advance
# AND recordInteraction/makeDeal/the trust belts) a per-user buffer that drains into the next
# `record_turn`, and a fold-bearing drop additionally emits a RED-eligible `sync:dropped-fold`
# health event. The beat-continuity check in `record_turn` is the safety net: an unaccounted
# beatSeq gap (the board moved by more than this turn's counted stale rejections explain) emits the
# same RED event even when nothing called `note_stale_rejection` at all.
_PENDING_STALE: dict[str, int] = {}
# The last recorded `beatSeqAfter` per user — the baseline the next turn's `beatSeqBefore` is
# checked against for continuity. In-process only (a restart re-derives from the next live turn).
_LAST_BEAT_AFTER: dict[str, int] = {}

# ── ORW-150: FE-OWNED engine writes that move beatSeq OUTSIDE a ledgered turn ──
# The per-player-message `noteMessage` (+1 each) and the E22 fallback `recordInteraction` run between turns
# (before the next turn's baseline read / after the last turn's record), so the between-turn gap check used to
# read them as "the board moved without this FE recording the write" (48 false `sync:dropped-fold` in one night).
# Each such write is counted here, per user, and drained into the next `record_turn` where it is subtracted
# from the unexplained gap. A genuinely unrecorded move still exceeds the allowance and still fires.
_PENDING_FE_WRITES: dict[str, int] = {}

# ── ORW-435: count FE-owned writes at the ONE engine dispatch seam (`orwell_engine._call`) ──
# ORW-150 counted two named writers (noteMessage, the E22 fallback fold) by hand at their call sites. Live play still fired
# `sync:dropped-fold` ~31 times in ~65 turns: the deferred scene fold settled at the start of a turn (a `recordInteraction`
# between two ledgered windows) was never counted, and nothing guarantees the next writer would be. `note_engine_write` is
# now called from the dispatch seam for EVERY engine call, so a writer is counted by construction unless it is known not to
# bump beatSeq. The window: a write inside a ledgered turn (`begin_turn` .. `record_turn`) is already inside that turn's
# beatSeqBefore->After movement and is NOT an allowance for the next gap.
# A user -> the set of OPEN turn tokens. A turn that raises or is cancelled still closes its token (agent_loop's `finally`), and
# overlapping turns for one user each hold their own token, so one finishing never reopens the between-turn counting for another.
_IN_TURN: dict[str, set[int]] = {}
_TURN_SEQ = itertools.count(1)

#: ORW-435 (review): the engine tools the FE dispatches that COMMIT (persist -> bump beatSeq). ONLY these are counted as an FE-owned
#: between-turn write. An unknown / unclassified tool is NOT counted (the safe failure is a false alarm, never a hidden dropped write),
#: and is logged once. tests/test_orw435 fails when a tool the FE can call through `_call` is in none of the three sets below.
BUMPING_WRITES = frozenset({
    "noteMessage", "recordInteraction", "moveTo", "moveHouseguest", "markHouseguestMet", "recordImageBeat", "makeDeal", "diaryRoom",
    "confide", "exposeSecret", "tradeSecret", "surfaceInformationTo", "turnIn", "advanceGame", "updateCasting", "resolvePlayerMove", "searchForHouseguest",
    "accuseTie", "callInFavor", "askToTalkAlone", "askForPrivacy", "disposeAsk", "confront", "askJuror", "submitDecision", "hangOut", "nap", "requestSelfEviction", "cancelSelfEviction",
    "raiseSpectatorChoice", "formAlliance", "joinAlliance", "createCharacter", "preSeedCast", "recordCastGenesis", "advanceToFinale",
    "runCompetition",
    "settleWorld",  # ORW-1247 (world first): applies the turn's moves and the freeze, persists
})

#: Engine calls that are NOT reads but do not bump beatSeq: the "backgroundPersist" enrichments (durable save, no commit, no beatSeq
#: bump - GameSessionAdapter `backgroundPersist`), the admin / sandbox levers, and the non-PURE_READS read tools. A tool listed here is
#: classified (a decision was made) and is never counted.
NON_BUMPING_WRITES = frozenset({
    # ORW-1294: `disposePromise` writes the player's typed promise into the open ledger (the same writer as recordOpenLedger / recordPromiseTerm); it commits nothing and bumps no beat
    "disposePromise",
    "recordRoomCanon", "recordTexture", "recordNarrationUse", "recordToastsShown", "recordOpenLedger", "recordHeldAssurance", "resolveOpenLedger", "recordDaySummary", "recordLookExtras", "recordCardRepair", "recordNpcTraits",
    "recordNpcReflections", "recordEpisodeTitles", "recordHouseCulture", "recordGroupIdentity", "recordAllianceName", "recordWorldSnapshot", "recordCastProfile", "recordCastIdentity",
    "recordProducerProfile", "recordCompetitionFiction", "recordOffscreenSceneTexture", "noteReplyDelivered",
    # ORW-1189: FE bookkeeping at the end of a turn; marks the told competition exits on the live competition, no commit and no beatSeq bump
    "markCompetitionVoiced",
    # ORW-1357: `joinConversation` moves a zone seat inside the player's room; the engine persists it with the next commit, so it bumps no beat
    "joinConversation",
    # admin / sandbox levers and next-season warm-up: not turn-time writes, no beatSeq bump counted
    "configure", "overrideMechanic", "manageSandbox", "setTimeOfDay", "setBehavioralFlags", "preSeedNextSeason",
    # reads that are not in the read cache's PURE_READS
    "getOffscreenSceneSkeletons", "recordPromiseTerm", "dayLedger", "openLedgerHere", "roomCanonOf", "groupsAwaitingWords", "allianceNameTickets", "recallSceneMemories", "seasonRetrospective", "sealedFromHouse",
    "summonHouseguest",  # ORW-1247 S9: queues the arrival (applied and persisted by the settle that follows); the call itself bumps no beat
    "knowledgeScopeManifest", "producerVault", "premiereIntros", "finaleView", "getPortraitPrompt", "sandboxHealth",
    "turnFacts", "inspectNonVaultState", "getBehavioralFlags", "playerTagline", "worldSnapshotView", "endOfSessionSummary", "askProducers",
})

# ── ORW-1014: who made the turn's engine change - the narrator's tool call, or a belt? ──
# Prod 2026-11-26 (47 turns): the narrator called a game tool on 5, belts did the rest. A per-turn driver makes that rate a health number, not a feeling.
#: Belts that COMMIT an engine change the narrator did not make (the FE called the tool for it). Advisory belts (nudges, notes, steers, re-grounds,
#: strips) change no engine state and are not listed. `forced-tool-choice:*` is NOT here: the narrator made that call, the wire only demanded it.
ENGINE_CHANGE_BELT_PREFIXES = ("auto-", "forced-advance", "player-move-intent", "bedtime-turn-in-direct", "nap-direct", "casting-record-belt",
                               "pre-resolve-npc-ceremony")
#: A direct belt run is also logged as a tool event; it is the belt's call, not the narrator's. belt prefix -> the tool it runs.
_BELT_RUN_TOOLS = {"bedtime-turn-in-direct": "turnIn", "nap-direct": "nap"}
#: FE bookkeeping writes that are never the narrator's game act.
_NOT_A_NARRATOR_ACT = frozenset({"noteMessage"})


#: ORW-1011 C3: a commit the front end made from the pre-reply plan (`plan-commit:<tool>`). It is not a narrator call and not a belt: it is counted under its own label,
#: and the tool event it leaves behind (so the scene belt stands down) is not read as the narrator's.
PLAN_COMMIT_PREFIX = "plan-commit:"


def classify_driver(tools_called: Any, belts_fired: Any) -> str:
    """'narrator' (a game tool call only), 'belt' (a belt-committed change only), 'both', 'plan' (only commits from the plan), or 'none' (no engine change this turn).
    A plan commit never counts as the narrator and never as a belt; beside a narrator call or a belt the turn keeps that label (the plan turn count is reported on its own)."""
    belts = {str(n): c for n, c in (belts_fired or {}).items()} if isinstance(belts_fired, dict) else {}
    belt_names = [n for n in belts if n.startswith(ENGINE_CHANGE_BELT_PREFIXES)]
    plan_names = [n for n in belts if n.startswith(PLAN_COMMIT_PREFIX)]
    belt_ran = {t for b, t in _BELT_RUN_TOOLS.items() if any(n.startswith(b) for n in belt_names)}
    plan_ran = {n[len(PLAN_COMMIT_PREFIX):] for n in plan_names}
    tools = [t for t in (tools_called or []) if isinstance(t, str)]
    narrator = any(t in BUMPING_WRITES and t not in _NOT_A_NARRATOR_ACT and t not in belt_ran and t not in plan_ran for t in tools)
    belt = bool(belt_names)
    plan = bool(plan_names)
    if belt and narrator:
        return "both"
    if narrator:
        return "narrator"
    if belt:
        return "belt"  # a belt that fired is counted even beside a plan commit (the plan did not cover that change)
    return "plan" if plan else "none"


#: ORW-1014 (written definition, design doc 2026-11-13 "Revision 2026-11-28"): SCHEDULED ENGINE FLOW is a commit the show's own staged schedule makes, with no player act and no
#: narrator omission behind it: the premiere entrance and toast arrivals, released by the engine before the reply (`premiere-arrival-pre-release`) or deferred to the next
#: turn's release (`premiere-arrival-postreply-deferred`). It is reported on its own (`engineFlowTurns`) and is NOT a narrator failure. It is NOT in ENGINE_CHANGE_BELT_PREFIXES, so it
#: never counted as belt-driven: the recount under this definition leaves `drivenBy` and both rates exactly as they were, and only adds the visible count. Advisory belts
#: stay advisory. Nothing that replaces a player act or a narrator call (`auto-*`, `forced-advance*`, `player-move-intent`, the direct belts) is ever listed here.
SCHEDULED_FLOW_BELT_PREFIXES = ("premiere-arrival-",)
#: The act-first round's own commits are model tool calls (`act-first:<tool>`): a turn the ledger could not row still counts them as tool calls.
_ACT_FIRST_PREFIX = "act-first:"


def scheduled_flow_belts(belts_fired: Any) -> list[str]:
    """The scheduled-engine-flow belt names that fired (see SCHEDULED_FLOW_BELT_PREFIXES)."""
    belts = belts_fired if isinstance(belts_fired, dict) else {}
    return sorted(str(n) for n in belts if str(n).startswith(SCHEDULED_FLOW_BELT_PREFIXES))


_UNKNOWN_LOGGED: dict[str, float] = {}
_UNKNOWN_LOG_EVERY_S = 300.0

# ── ORW-439: which engine tools did this FE dispatch BETWEEN turns (counted or not)? ──
# Used only to explain a beatSeq gap: a bump caused by a tool the FE itself dispatched in the window is a COUNTING miss (a wrong list,
# a tool that bumps twice, a commit that lands after the call returned), not an unrecorded state change. Per user, tool NAME -> calls;
# drained at `record_turn` with the other between-turn buffers. Names only; bounded.
# SPAN: exactly the writes between the previous ledgered turn's end and this turn's start - the same span as the beatSeq gap it is
# compared against (`_LAST_BEAT_AFTER` -> this turn's beatSeqBefore). It is therefore reset everywhere the per-window counters
# (`_PENDING_FE_WRITES`) are reset: consumed at `record_turn`, dropped by `clear()` and `park_pending_unledgered_turn()`, and put
# back with them when a durable write fails. Writes inside a turn (`_IN_TURN`) are never recorded here.
_WINDOW_DISPATCHED: dict[str, dict[str, int]] = {}
#: A tool may legitimately commit twice in ONE call (e.g. a write plus its follow-up commit); more bumps than this per dispatch this
#: FE made are not explained by this FE's own calls, so the gap stays a red alarm.
MAX_BUMPS_PER_DISPATCH = 2
#: ORW-1017: the engine reports, in each committing result, how many beats that call committed (`beatsCommitted`). The ledger sums them per
#: tool in the same window record, under the key `<tool>@beats`, so every reset / restore of `_WINDOW_DISPATCHED` carries them. When a tool
#: has such a total, `classify_gap` compares exact counts for it; with none (an older engine) it falls back to MAX_BUMPS_PER_DISPATCH.
_BEATS_KEY = "@beats"
#: ORW-1608: a KEYED call whose reply carried no `beatsCommitted` is a repeat the engine answered from its cache (a reconnect resend). Its first reply may never have reached this FE, so how many beats
#: the call committed is unknown: the tool is marked `<tool>@replay` in the same window record, and `classify_gap` lifts the per-call cap for it (a reported count, when one arrived, still wins).
_REPLAY_KEY = "@replay"
_OUTSIDE_A_TOOL_CALL = "outside-a-tool-call"  # the engine's cause label for a commit made with no tool call running
_MAX_GAP_BUMPS = 16

# ── ORW-186: belt telemetry from turns that are never ledgered (casting) ──
# Belt / forced-choice counts buffer per user and drain at the next `record_turn`. Casting turns are never
# ledgered, so their counts (a casting-record belt, a voiced re-ground) landed on the FIRST GAME turn's row and
# sent investigators to a turn where nothing fired. `park_pending_unledgered_turn` moves them here instead:
# they stay in the playtest totals (`get_belt_totals` / `get_forced_choice_totals`) but never on a game-turn row.
_PARKED_BELTS: dict[str, dict[str, int]] = {}
#: ORW-1014 metric gap (prod 2026-11-28: 26 player messages, 12 `driver=` lines): every player message is now accounted for. `_RECORDED` counts the rows `record_turn` wrote
#: (the agent loop compares it across a turn to see a turn that never reached its row); `_CASTING_TURNS` counts the casting-interview messages (never game turns, never rowed).
_RECORDED: dict[str, int] = {}
#: ORW-1143: how many unledgered rows `record_unledgered_turn` wrote per user this process (a failed turn is accounted once, by whichever layer saw it first).
_UNLEDGERED: dict[str, int] = {}
_CASTING_TURNS: dict[str, int] = {}
_PARKED_FORCED: dict[str, dict[str, dict[str, int]]] = {}


def _key(user: str | None) -> str:
    # A missing user maps to the same "default" bucket the rest of the relay uses.
    return (user or "default").strip() or "default"


def _load() -> dict:
    try:
        data = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception:
        # A corrupt store must never break the game: fall back to "no ledger".
        return {}


# ── coercion (the Vault-free floor) ──────────────────────────────────────────────


def _clean_int(v: Any) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        return 0
    return n if n >= 0 else 0


def _clean_id(v: Any) -> str:
    """A short identifier — coerced to a clipped string (never a body)."""
    if v is None:
        return ""
    try:
        s = str(v)
    except Exception:
        return ""
    return s[:_MAX_NAME_LEN]


def _clean_names(v: Any) -> list[str]:
    """A list of tool/event NAMES — short tokens only, deduped-by-position, bounded.
    A single string is treated as a one-element list; anything unusable ⇒ []."""
    if v is None:
        return []
    if isinstance(v, str):
        items: Iterable[Any] = [v]
    elif isinstance(v, (list, tuple)):
        items = v
    else:
        return []
    out: list[str] = []
    for item in items:
        if len(out) >= _MAX_NAMES:
            break
        try:
            s = str(item).strip()
        except Exception:
            continue
        if s:
            out.append(s[:_MAX_NAME_LEN])
    return out


def _clean_belt_map(v: Any) -> dict[str, int]:
    """A {beltName: count} map — short name tokens to positive ints only, bounded.
    Anything unusable ⇒ {}. The Vault-free floor: a body can never ride a belt name."""
    if not isinstance(v, dict):
        return {}
    out: dict[str, int] = {}
    for name, count in v.items():
        if len(out) >= _MAX_NAMES:
            break
        try:
            s = str(name).strip()
        except Exception:
            continue
        n = _clean_int(count)
        if s and n > 0:
            out[s[:_MAX_NAME_LEN]] = n
    return out


def _clean_forced_map(v: Any) -> dict[str, dict[str, int]]:
    """A ``{tool: {"honored": n, "ignored": n}}`` map — short name tokens to non-negative
    outcome counts only, bounded. Anything unusable ⇒ {}. The same Vault-free floor as
    ``_clean_belt_map``: a body can never ride a tool name or a count."""
    if not isinstance(v, dict):
        return {}
    out: dict[str, dict[str, int]] = {}
    for name, counts in v.items():
        if len(out) >= _MAX_FORCED_TOOLS:
            break
        try:
            s = str(name).strip()
        except Exception:
            continue
        if not s or not isinstance(counts, dict):
            continue
        honored = _clean_int(counts.get("honored"))
        ignored = _clean_int(counts.get("ignored"))
        if honored or ignored:
            out[s[:_MAX_NAME_LEN]] = {"honored": honored, "ignored": ignored}
    return out


def _entry(
    *,
    session: Any,
    turn_id: Any,
    beat_seq_before: Any,
    beat_seq_after: Any,
    tools_called: Any,
    nudges_fired: Any,
    auto_backfills: Any,
    desync_detected: Any,
    stale_rejections: Any,
    idempotency_hits: Any,
    belts_fired: Any = None,
    forced_choice: Any = None,
) -> dict:
    """Build the bounded, Vault-free entry. Every field is coerced to a scalar / id /
    name; there is no path for a free-form body to land in the stored shape."""
    return {
        "ts": int(time.time() * 1000),
        "turnId": _clean_id(turn_id),
        "session": _clean_id(session),
        "beatSeqBefore": _clean_int(beat_seq_before),
        "beatSeqAfter": _clean_int(beat_seq_after),
        "toolsCalled": _clean_names(tools_called),
        "nudgesFired": _clean_int(nudges_fired),
        "autoBackfills": _clean_int(auto_backfills),
        "desyncDetected": bool(desync_detected),
        "staleRejections": _clean_int(stale_rejections),
        "idempotencyHits": _clean_int(idempotency_hits),
        "beltsFired": _clean_belt_map(belts_fired),
        # T0-4: attempt-counted forced-tool_choice outcomes, sibling to beltsFired above.
        "forcedChoice": _clean_forced_map(forced_choice),
        # ORW-1014: who made this turn's engine change (narrator tool call / belt / both / none).
        "drivenBy": classify_driver(_clean_names(tools_called), _clean_belt_map(belts_fired)),
    }


# ── public API ───────────────────────────────────────────────────────────────────


def note_belt_fire(user: str | None, belt: Any, n: Any = 1) -> None:
    """Count one guardrail-belt firing for ``user`` (gap #3 belt-fire telemetry).

    Fail-soft and cheap: the fire lands in an in-memory per-user buffer (belt NAMES +
    small counts only — the same Vault-free coercion floor as every ledger field) and is
    drained into the next ``record_turn`` entry's ``beltsFired`` map. ``get_belt_totals``
    reads buffered fires too, so pre-turn / pre-game belts are measurable even before a
    live turn records. Never raises; telemetry must never hurt the app."""
    try:
        try:
            name = str(belt).strip()[:_MAX_NAME_LEN]
        except Exception:
            return
        count = _clean_int(n)
        if not name or count <= 0:
            return
        k = _key(user)
        with _LOCK:
            if name in _BELT_APPLIED or len(_BELT_APPLIED) < _MAX_STEER_NAMES:  # ORW-1042: the process-wide applied count beside the attempts
                _BELT_APPLIED[name] = _BELT_APPLIED.get(name, 0) + count
            bucket = _PENDING_BELTS.setdefault(k, {})
            if name not in bucket and len(bucket) >= _MAX_NAMES:
                return  # bounded: never grow past the name cap
            bucket[name] = bucket.get(name, 0) + count
    except Exception:  # pragma: no cover - defence in depth
        pass


def _emit_dropped_fold(user: str | None, reason: str, *, beat_gap: Any = None,
                       stale: Any = None) -> None:
    """Emit ONE RED-eligible ``sync:dropped-fold`` health event (the A-S3 latent, made visible).

    A dropped fold is a scene's only record of a hidden relationship impact evaporating — a real,
    already-happened play lost (mandate #4 / I4). It is UNCORRECTED (the fold did not land), so it
    surfaces RED, never cloaked. Fail-soft: telemetry must never hurt the app."""
    try:
        from src import log_rings as _lr
        _gap = _clean_int(beat_gap) if beat_gap is not None else None
        detail = reason
        if _gap:
            detail += f" (beatSeq gap {_gap}"
            if stale is not None:
                detail += f", {_clean_int(stale)} stale-rejection(s) counted"
            detail += ")"
        _lr.record_soft_failure("sync:dropped-fold", detail, corrected=None, user=user)
    except Exception:  # pragma: no cover - defence in depth
        pass


#: RC6: the default dropped-fold cause when a caller passes none (back-compat: the stale-beat 409 path).
_DEFAULT_DROP_CAUSE = "a fold-bearing recordInteraction/deal write was dropped on a stale-beat 409"


def note_stale_rejection(user: str | None, n: Any = 1, *, dropped_fold: bool = False,
                         beat_gap: Any = None, cause: Any = None) -> None:
    """Count StaleBeatError 409s this FE reconciled (0065 Part A) — for EVERY stale-handling path,
    not just the advance path. The count buffers per user and drains into the next ``record_turn``
    entry's ``staleRejections`` (mirroring ``note_belt_fire``), so a ``recordInteraction`` stale-drop
    can no longer show ``staleRejections:0``.

    ``dropped_fold=True`` marks that a FOLD-BEARING call's stale-409 ended with the fold DROPPED (the
    A-S3 latent): a RED-eligible ``sync:dropped-fold`` health event is emitted immediately so the lost
    consequence is never invisible. ``cause`` (RC6, bounded short slug) overrides the default drop
    forensic — the hardcoded ``stale-409`` cause was misleading for the non-stale drop sites (a queue
    overflow, a terminal non-stale retry failure); default keeps the stale-409 wording for back-compat.
    Never raises; telemetry must never hurt the app."""
    try:
        count = _clean_int(n)
        if count <= 0:
            count = 1
        k = _key(user)
        with _LOCK:
            _PENDING_STALE[k] = _PENDING_STALE.get(k, 0) + count
        if dropped_fold:
            reason = (str(cause).strip()[:_MAX_NAME_LEN] if cause else "") or _DEFAULT_DROP_CAUSE
            _emit_dropped_fold(user, reason, beat_gap=beat_gap, stale=count)
    except Exception:  # pragma: no cover - defence in depth
        pass


def _drain_pending_stale(user_key: str) -> int:
    """Pop (and return) the user's buffered stale-rejection count. Caller holds no lock."""
    with _LOCK:
        return _PENDING_STALE.pop(user_key, 0) or 0


def note_fe_write(user: str | None, n: Any = 1) -> None:
    """ORW-150 - count FE-owned engine write(s) (a `noteMessage`, an E22 fallback fold) that moved the engine's beatSeq
    outside a ledgered turn window. Drains into the next `record_turn`'s gap allowance. Never raises."""
    try:
        count = _clean_int(n)
        if count <= 0:
            return
        k = _key(user)
        with _LOCK:
            _PENDING_FE_WRITES[k] = _PENDING_FE_WRITES.get(k, 0) + count
    except Exception:  # pragma: no cover - defence in depth
        pass


def begin_turn(user: str | None) -> int:
    """ORW-435 - mark the start of a ledgered live-game turn (call where the turn's beatSeqBefore baseline is read). Writes the FE
    dispatches until the turn closes are inside that turn's own beat movement and are not counted as between-turn writes. Returns this
    turn's token (0 on failure) for `end_turn` / `record_turn(turn_token=)`. Never raises."""
    try:
        token = next(_TURN_SEQ)
        with _LOCK:
            _IN_TURN.setdefault(_key(user), set()).add(token)
        return token
    except Exception:  # pragma: no cover - defence in depth
        return 0


def turn_open(user: str | None) -> bool:
    """ORW-1490 - is a ledgered live-game turn open for this user right now (between `begin_turn` and `end_turn`)? Never raises."""
    try:
        with _LOCK:
            return bool(_IN_TURN.get(_key(user)))
    except Exception:  # pragma: no cover - defence in depth
        return False


def end_turn(user: str | None, token: int | None = None) -> None:
    """ORW-435 - close a turn window. Idempotent: closing a token twice (record_turn, then the loop's `finally`) is a no-op, and closing
    one token leaves any overlapping turn of the same user open. `token=None` closes every open window for the user. Never raises."""
    try:
        k = _key(user)
        with _LOCK:
            open_ = _IN_TURN.get(k)
            if open_ is None:
                return
            if token is None:
                open_.clear()
            else:
                open_.discard(token)
            if not open_:
                _IN_TURN.pop(k, None)
    except Exception:  # pragma: no cover - defence in depth
        pass


def _wrote(name: str, result: Any) -> bool:
    """Did this engine call commit (bump beatSeq)? A refused / no-op / duplicate answer committed nothing."""
    if name not in BUMPING_WRITES:
        return False
    if isinstance(result, dict):
        if result.get("accepted") is False:
            return False
        if result.get("duplicate") is True or result.get("replay") is True or result.get("replayed") is True:
            return False  # an idempotent mutator answering a repeat: the first call already bumped (review of #2743)
        if result.get("status") in ("noop", "illegal"):
            return False
        move = result.get("playerMove")
        if "playerMove" in result and not isinstance(move, dict):
            return False  # resolvePlayerMove found no clear move: nothing committed
    return True


def _note_unclassified(name: str) -> None:
    """A tool in none of BUMPING_WRITES / NON_BUMPING_WRITES / PURE_READS: not counted (safe), but visible - one INFO line per tool per window."""
    try:
        if name in BUMPING_WRITES or name in NON_BUMPING_WRITES:
            return
        from src import engine_read_cache as _erc
        if name in _erc.PURE_READS:
            return
        now = time.monotonic()
        with _LOCK:
            last = _UNKNOWN_LOGGED.get(name)
            if last is not None and now - last < _UNKNOWN_LOG_EVERY_S:
                return
            _UNKNOWN_LOGGED[name] = now
        logger.info("[orwell] sync-ledger: engine tool %r is not classified (bumping / non-bumping / read); not counted as a between-turn write", name)
    except Exception:  # failsoft-ok: observability-only
        pass


def _note_window_dispatch(user_key: str, name: str) -> None:
    """ORW-439: remember that this FE dispatched `name` between turns (name only; bounded)."""
    nm = _clean_names([name])
    if not nm:
        return
    with _LOCK:
        bucket = _WINDOW_DISPATCHED.setdefault(user_key, {})
        if nm[0] in bucket or len(bucket) < _MAX_NAMES:
            bucket[nm[0]] = bucket.get(nm[0], 0) + 1


def _note_window_beats(user_key: str, name: str, result: Any, keyed: bool = False) -> None:
    """ORW-1017: add the beats the engine says this call committed to the window record (a number only; absent or invalid = not reported).
    ORW-1608: a keyed call with no count is marked a replay (see `_REPLAY_KEY`)."""
    n = result.get("beatsCommitted") if isinstance(result, dict) else None
    nm = _clean_names([name])
    if nm and keyed and isinstance(result, dict) and (isinstance(n, bool) or not isinstance(n, int) or n <= 0):
        if result.get("applied") is False or result.get("error") or str(result.get("outcome") or "") in ("nobody", "refused", "declined", "noop"):
            return   # a fresh call that changed nothing (nobody to ask, a refusal) is a no-op, not a repeat answered from the cache
        with _LOCK:
            bucket = _WINDOW_DISPATCHED.setdefault(user_key, {})
            key = nm[0] + _REPLAY_KEY
            if key in bucket or len(bucket) < 2 * _MAX_NAMES:
                bucket[key] = bucket.get(key, 0) + 1
        return
    if not nm or isinstance(n, bool) or not isinstance(n, int) or n <= 0:
        return
    with _LOCK:
        bucket = _WINDOW_DISPATCHED.setdefault(user_key, {})
        key = nm[0] + _BEATS_KEY
        if key in bucket or len(bucket) < 2 * _MAX_NAMES:
            bucket[key] = bucket.get(key, 0) + n


def note_engine_write(user: str | None, name: str, result: Any = None, keyed: bool = False) -> None:
    """ORW-435 - called from the ONE engine dispatch seam after a non-read engine call LANDED. Counts it as an FE-owned beatSeq
    write unless it is known not to bump (NON_BUMPING_WRITES), the engine reported it a no-op/refusal, or it ran inside a
    ledgered turn. Vault-free: only the tool NAME is looked at. Never raises."""
    try:
        k = _key(user)
        with _LOCK:
            if _IN_TURN.get(k):
                return
        _note_unclassified(str(name))
        _note_window_dispatch(k, str(name))
        _note_window_beats(k, str(name), result, keyed)
        if _wrote(str(name), result):
            note_fe_write(user)
    except Exception:  # pragma: no cover - defence in depth
        pass


def _drain_pending_fe_writes(user_key: str) -> int:
    with _LOCK:
        return _PENDING_FE_WRITES.pop(user_key, 0) or 0


def park_pending_unledgered_turn(user: str | None) -> None:
    """ORW-186 - call at the end of a turn that is never ledgered (casting). Moves the user's buffered belt / forced-choice
    counts into the parked totals (still visible in `get_belt_totals` / `get_forced_choice_totals`) so the next LEDGERED game
    turn's row does not inherit them. Also drops the buffered stale/FE-write counts: their gap baseline does not exist yet.
    Never raises."""
    try:
        k = _key(user)
        with _LOCK:
            _IN_TURN.pop(k, None)
            _CASTING_TURNS[k] = _CASTING_TURNS.get(k, 0) + 1
        belts = _drain_pending_belts(k)
        forced = _drain_pending_forced(k)
        _drain_pending_stale(k)
        _drain_pending_fe_writes(k)
        with _LOCK:
            _WINDOW_DISPATCHED.pop(k, None)  # ORW-439: same span as the FE-write count it sits beside
            _PENDING_CUTS.pop(k, None)  # a casting reply's cuts are not a game turn's
            _PENDING_COUNTERS.pop(k, None)
        logger.info("[orwell] sync-ledger casting turn user=%s (interview message: not a game turn, not rowed) belts=[%s]", k,
                    ",".join(f"{n}:{c}" for n, c in belts.items()) or "-")
        with _LOCK:
            if belts:
                pb = _PARKED_BELTS.setdefault(k, {})
                for name, count in belts.items():
                    pb[name] = pb.get(name, 0) + count
            if forced:
                pf = _PARKED_FORCED.setdefault(k, {})
                for name, counts in forced.items():
                    e = pf.setdefault(name, {"honored": 0, "ignored": 0})
                    e["honored"] += counts.get("honored", 0)
                    e["ignored"] += counts.get("ignored", 0)
    except Exception:  # pragma: no cover - defence in depth
        pass


def recorded_count(user: str | None) -> int:
    """How many rows `record_turn` has written for the user this process (the agent loop compares it across a turn). Never raises."""
    try:
        with _LOCK:
            return _RECORDED.get(_key(user), 0)
    except Exception:  # pragma: no cover
        return 0


def unledgered_count(user: str | None) -> int:
    """How many unledgered rows `record_unledgered_turn` wrote for the user this process. Never raises."""
    try:
        with _LOCK:
            return _UNLEDGERED.get(_key(user), 0)
    except Exception:  # pragma: no cover
        return 0


def record_unledgered_turn(user: str | None, *, session: Any = None, reason: str = "no-record") -> None:
    """ORW-1014 metric gap: a live-game turn that never reached `record_turn` (prod 2026-11-28 01:48Z: the act-first turn died with an UnboundLocalError, no `driver=` line, and its belts
    landed on the NEXT turn's row). Writes its own row so the turn is counted: `unledgered` names why (failed / closed / no-record), the buffered belts drain onto THIS row, and the
    driver is read from them (an `act-first:<tool>` belt is the model's own tool call). The beat baseline and the gap check are left alone (nothing here is a beat reading). Never raises."""
    try:
        k = _key(user)
        with _LOCK:
            _IN_TURN.pop(k, None)
        belts = _drain_pending_belts(k)
        forced = _drain_pending_forced(k)
        _drain_pending_stale(k)
        _drain_pending_fe_writes(k)
        with _LOCK:
            _WINDOW_DISPATCHED.pop(k, None)
            counters = _PENDING_COUNTERS.pop(k, None) or {}  # ORW-1249: a pause line on a turn that never reached record_turn is still counted, on this row
        tools = [n[len(_ACT_FIRST_PREFIX):] for n in belts if str(n).startswith(_ACT_FIRST_PREFIX)]
        entry = _entry(session=session, turn_id=session, beat_seq_before=0, beat_seq_after=0, tools_called=tools, nudges_fired=0, auto_backfills=0,
                       desync_detected=False, stale_rejections=0, idempotency_hits=0, belts_fired=belts, forced_choice=forced)
        entry["unledgered"] = _clean_id(reason) or "no-record"
        entry["counters"] = dict(counters)
        if entry["unledgered"] == "failed":
            entry["drivenBy"] = "error"  # ORW-1143: a turn that died is its own driver, never read as narrator / belt / none
        with _LOCK:
            _UNLEDGERED[k] = _UNLEDGERED.get(k, 0) + 1
        with _FILE_LOCK:
            data = _load()
            bucket = data.get(k)
            bucket = bucket if isinstance(bucket, list) else []
            bucket.append(entry)
            data[k] = bucket[-_MAX_PER_USER:]
            atomic_write_json(str(LEDGER_PATH), data, indent=2)
        _log_line(k, entry)
    except Exception:  # pragma: no cover - defence in depth
        pass


def note_belt(user: str | None, belt: Any, n: Any = 1) -> None:
    """The thin never-raises convenience wrapper over :func:`note_belt_fire` for belt call
    sites OUTSIDE this module (chat_helpers / tool_implementations / the agent loop) — one
    name to call instead of the 4x-duplicated inline try/except blocks. Identical semantics;
    belt-fire telemetry must never hurt the app."""
    try:
        note_belt_fire(user, belt, n)
    except Exception:  # pragma: no cover - defence in depth (note_belt_fire already swallows)
        pass


def note_forced_choice(user: str | None, tool: Any, *, honored: bool) -> None:
    """T0-4 — count one forced-``tool_choice`` ATTEMPT for ``user``, with its outcome.

    Unlike ``note_belt_fire`` (success-gated: a count means the correction landed),
    this fires for EVERY resolved attempt — call it exactly once per forced selection,
    after the round has resolved whether the forced tool actually landed
    (``honored=True``) or was silently ignored (``honored=False``). Buffers per-user in
    memory (same shape/discipline as the belt buffer) and drains into the next
    ``record_turn``'s ``forcedChoice`` map. Never raises; telemetry must never hurt the
    app."""
    try:
        try:
            name = str(tool).strip()[:_MAX_NAME_LEN]
        except Exception:
            return
        if not name:
            return
        k = _key(user)
        with _LOCK:
            bucket = _PENDING_FORCED.setdefault(k, {})
            if name not in bucket and len(bucket) >= _MAX_FORCED_TOOLS:
                return  # bounded: never grow past the tool-name cap
            entry = bucket.setdefault(name, {"honored": 0, "ignored": 0})
            entry["honored" if honored else "ignored"] += 1
    except Exception:  # pragma: no cover - defence in depth
        pass


def _drain_pending_forced(user_key: str) -> dict[str, dict[str, int]]:
    """Pop (and return) the user's buffered forced-choice attempts. Caller holds no lock."""
    with _LOCK:
        return _PENDING_FORCED.pop(user_key, {}) or {}


def get_forced_choice_totals(user: str | None) -> dict[str, dict[str, int]]:
    """Aggregate ``{tool: {"attempted", "honored", "ignored"}}`` for ``user`` — the T0-4
    attempt-counted forced-``tool_choice`` telemetry: the retained ring PLUS any still-buffered
    attempts, per-user scoped. A missing/corrupt store answers {}."""
    k = _key(user)
    totals: dict[str, dict[str, int]] = {}

    def _fold(m: Any) -> None:
        for name, counts in _clean_forced_map(m).items():
            e = totals.setdefault(name, {"honored": 0, "ignored": 0})
            e["honored"] += counts["honored"]
            e["ignored"] += counts["ignored"]

    with _FILE_LOCK:
        bucket = _load().get(k)
    with _LOCK:
        pending = {t: dict(c) for t, c in (_PENDING_FORCED.get(k) or {}).items()}
        parked_f = {t: dict(c) for t, c in (_PARKED_FORCED.get(k) or {}).items()}
    if isinstance(bucket, list):
        for e in bucket:
            if isinstance(e, dict):
                _fold(e.get("forcedChoice"))
    _fold(pending)
    _fold(parked_f)
    for counts in totals.values():
        counts["attempted"] = counts["honored"] + counts["ignored"]
    return totals


_STEER_COUNTS: dict[str, int] = {}
_MAX_STEER_NAMES = 64


def note_steer(name: Any) -> None:
    """ORW-1042: count one steer / re-ground directive produced (name + count only, process-wide, bounded). Never raises."""
    try:
        n = str(name).strip()[:_MAX_NAME_LEN]
        with _LOCK:
            if n and (n in _STEER_COUNTS or len(_STEER_COUNTS) < _MAX_STEER_NAMES):
                _STEER_COUNTS[n] = _STEER_COUNTS.get(n, 0) + 1
    except Exception:  # pragma: no cover
        pass


def get_steer_counts() -> dict[str, int]:
    with _LOCK:
        return dict(_STEER_COUNTS)

def counted_steer(fn=None, *, always: bool = False):
    """ORW-1042: every steer / re-ground builder writes ONE INFO line (name only, no content) and ONE counter when it produces something, so a directive that
    changes the next narration is never invisible. The counter is process-wide (``get_steer_counts``, on the admin health snapshot as ``steerCounts``); a stash
    that is never drained still shows here, and the drain sites keep their own belt counts. The result is returned unchanged. ``always=True`` is for a STASH
    function that returns nothing: every call is one stash. Used by ``routes/chat_helpers.py`` and ``src/agent_loop.py``; a test fails when a function named
    ``*_steer`` or ``*_reground`` is neither wrapped nor listed there as exempt."""
    import functools
    if fn is None:
        return lambda f: counted_steer(f, always=True)

    @functools.wraps(fn)
    def _w(*a, **k):
        out = fn(*a, **k)
        try:
            if out or always:
                note_steer(fn.__name__)
                logger.info("[orwell] steer %s", fn.__name__)
        except Exception:  # failsoft-ok: telemetry must never hurt the turn
            pass
        return out
    return _w



# ORW-1061: a bounded audit ring of the editing guards' applied drops (knowledge wall, presence wall, N-17 confession): which guard, why, for whom,
# how much it removed, and when. Never the sentence text (the narration stays out of the ledger); enough to sample a guard's false positives by
# turn and user. Process-wide, newest last, the oldest dropped past the cap.
_GUARD_SAMPLES_MAX = 200
_GUARD_SAMPLES: list[dict] = []

# ORW-1252 (turn contract step 7): sentences a guard removed from a shown reply, counted per turn row. `note_guard_sample` feeds this buffer; `record_turn` drains it
# into the row as `sentencesCut` (total) and `cutsByGuard` ({guard id: sentences}). A counter by guard id, never the text.
_PENDING_CUTS: dict[str, dict[str, int]] = {}

# ORW-1252: measurements that are NOT belts (a reply written a second time, a plain line shown in place of a reply). Kept apart from `beltsFired` so every reader
# of "corrective actions that fired this turn" sees exactly what it saw before. `note_counter` buffers; `record_turn` drains into the row's `counters` map.
_PENDING_COUNTERS: dict[str, dict[str, int]] = {}


def note_counter(user: str | None, name: Any, n: Any = 1) -> None:
    """ORW-1252: count one measurement (name and small count only) for the user's next turn row's ``counters`` map. Never raises."""
    try:
        s = str(name).strip()[:_MAX_NAME_LEN]
        c = _clean_int(n)
        if not s or c <= 0:
            return
        with _LOCK:
            b = _PENDING_COUNTERS.setdefault(_key(user), {})
            if s in b or len(b) < _MAX_NAMES:
                b[s] = b.get(s, 0) + c
    except Exception:  # pragma: no cover
        pass


_LAST_DRAINED_COUNTERS: dict[str, dict[str, int]] = {}


def this_turn_counters(user: str | None) -> dict[str, int]:
    """ORW-1309: the counters of the turn being finished: those already saved to its row (`record_turn` keeps a copy) plus any noted since. Never raises."""
    try:
        with _LOCK:
            out = dict(_LAST_DRAINED_COUNTERS.get(_key(user)) or {})
            for n, v in (_PENDING_COUNTERS.get(_key(user)) or {}).items():
                out[n] = out.get(n, 0) + v
            return out
    except Exception:  # pragma: no cover
        return {}


def peek_counters(user: str | None) -> dict[str, int]:
    """ORW-1309: a copy of the counters noted for the user's turn so far (the next row's `counters`), read without draining. Never raises."""
    try:
        with _LOCK:
            return dict(_PENDING_COUNTERS.get(_key(user)) or {})
    except Exception:  # pragma: no cover
        return {}


#: ORW-1310: the counter names a scene record leaves behind when it was NOT written by the narrator's own recordInteraction call: plan-commit (its tool event also lands) and the reading's
#: record-other commit (one-shot flag, no tool event). The overseer's shadow count reads them so a scene any path recorded is never counted as a lever the turn failed to handle.
SCENE_RECORD_COUNTERS = ("plan-commit:recordInteraction", "reading-commit:record-other")


def scene_recorded_this_turn(user: str | None) -> bool:
    """ORW-1310: True when plan-commit or the reading already recorded this turn's scene (read without draining). Never raises."""
    c = peek_counters(user)
    return any(c.get(k, 0) > 0 for k in SCENE_RECORD_COUNTERS)


#: ORW-1299: the after-the-reply extractors of closed facts that the card retires, by the name each counts under when it commits (`claim-commit:<tool>` besides).
POST_REPLY_EXTRACTORS = frozenset({"auto-move-player", "auto-record-deal", "auto-record-deal-renewal", "auto-answer-deal-offer", "auto-alliance", "auto-talk-alone",
                                   "auto-confide", "auto-expose-secret", "auto-trade-secret", "auto-record-promise"})


def _note_reading_misses(counters: dict, belts: dict) -> None:
    """ORW-1299's removal gate, measured while the extractors still act: on a turn the reading call read (a call, and no fallback), count the turn, and each commit an extractor still
    had to make as ``reading-missed:<name>`` (to be reviewed by hand). Names and counts only."""
    if not counters.get("reading-calls") or counters.get("reading-fallback"):
        return
    counters["reading-turns-read"] = 1
    for name, n in belts.items():
        if name in POST_REPLY_EXTRACTORS or name.startswith("claim-commit:"):
            counters[f"reading-missed:{name}"] = n


def note_guard_sample(user: str | None, guard: Any, reason: Any, sentences: Any = 1, chars: Any = 0) -> None:
    """ORW-1061: one applied guard drop into the audit ring (names and small numbers only). Never raises."""
    try:
        row = {
            "ts": round(time.time(), 1),
            "user": _key(user),
            "guard": str(guard).strip()[:_MAX_NAME_LEN],
            "reason": str(reason).strip()[:_MAX_NAME_LEN],
            "sentences": _clean_int(sentences),
            "chars": _clean_int(chars),
        }
        with _LOCK:
            _GUARD_SAMPLES.append(row)
            del _GUARD_SAMPLES[:-_GUARD_SAMPLES_MAX]
            if row["sentences"] and row["guard"]:
                pc = _PENDING_CUTS.setdefault(_key(user), {})
                if row["guard"] in pc or len(pc) < _MAX_NAMES:
                    pc[row["guard"]] = pc.get(row["guard"], 0) + row["sentences"]
    except Exception:  # pragma: no cover
        pass


# ORW-1042: per belt, how often its gate passed and it made its extraction call (ATTEMPTS), beside how often it applied a correction (APPLIED,
# counted inside `note_belt_fire`). Misses are attempts minus applied: the extraction found nothing, or the engine refused. Process-wide since start,
# names and counts only. A belt counted only as applied (a steer drained, a forced advance) simply has no attempts row.
_BELT_ATTEMPTS: dict[str, int] = {}
_BELT_APPLIED: dict[str, int] = {}
# ORW-1073: of a belt's misses, how many the ENGINE refused (the extraction found something and the engine said no), apart from "the extraction found nothing".
_BELT_REFUSED: dict[str, int] = {}


def note_belt_attempt(name: Any) -> None:
    """ORW-1042: count one belt attempt (its gate passed, its extraction call is next). Bounded; never raises."""
    try:
        n = str(name).strip()[:_MAX_NAME_LEN]
        with _LOCK:
            if n and (n in _BELT_ATTEMPTS or len(_BELT_ATTEMPTS) < _MAX_STEER_NAMES):
                _BELT_ATTEMPTS[n] = _BELT_ATTEMPTS.get(n, 0) + 1
    except Exception:  # pragma: no cover
        pass


def note_belt_refused(name: Any) -> None:
    """ORW-1073: count one belt attempt whose extraction found something and the engine refused it. Bounded; never raises."""
    try:
        n = str(name).strip()[:_MAX_NAME_LEN]
        with _LOCK:
            if n and (n in _BELT_REFUSED or len(_BELT_REFUSED) < _MAX_STEER_NAMES):
                _BELT_REFUSED[n] = _BELT_REFUSED.get(n, 0) + 1
    except Exception:  # pragma: no cover
        pass


def get_guard_samples(limit: int = 50) -> list[dict]:
    """ORW-1061: the newest guard drops (at most ``limit``), newest last."""
    with _LOCK:
        return [dict(r) for r in _GUARD_SAMPLES[-max(0, int(limit)):]]


def get_belt_precision() -> dict[str, dict[str, int]]:
    """ORW-1042: ``{belt: {attempts, applied, missed, refused, foundNothing}}`` for every belt that counts attempts (missed = attempts - applied, never below 0)."""
    with _LOCK:
        out = {}
        for n, a in _BELT_ATTEMPTS.items():
            ap = _BELT_APPLIED.get(n, 0)
            missed = max(0, a - ap)
            ref = min(missed, _BELT_REFUSED.get(n, 0))   # ORW-1073: a refusal is a miss the engine caused; the rest found nothing
            out[n] = {"attempts": a, "applied": ap, "missed": missed, "refused": ref, "foundNothing": missed - ref}
        return out


def get_driver_totals(user: str | None) -> dict[str, Any]:
    """ORW-1014 - who drove the engine changes, over the retained ring: ``turns``, ``narratorToolTurns`` (a narrator game-tool call this turn),
    ``beltDrivenTurns`` (a belt committed a change this turn), the split ``narratorOnly`` / ``beltOnly`` / ``both`` / ``none``, and the two rates
    (0..1, None with no turns). Recomputed from each row's tools and belts, so rows written before the field existed count too."""
    k = _key(user)
    with _FILE_LOCK:
        bucket = _load().get(k)
    split = {"narrator": 0, "belt": 0, "both": 0, "none": 0, "plan": 0}
    n = af = flow = unl = pt = err = 0
    if isinstance(bucket, list):
        for e in bucket:
            if isinstance(e, dict):
                n += 1
                if any(str(b).startswith("act-first:") for b in (e.get("beltsFired") or {})):
                    af += 1  # ORW-1014 PR 2: the act-first round committed an act this turn (counted as a tool call: the model made it)
                if scheduled_flow_belts(e.get("beltsFired")):
                    flow += 1
                if any(str(b).startswith(PLAN_COMMIT_PREFIX) for b in (e.get("beltsFired") or {})):
                    pt += 1
                if e.get("unledgered"):
                    unl += 1
                if e.get("drivenBy") == "error":
                    err += 1
                split[classify_driver(e.get("toolsCalled"), e.get("beltsFired"))] += 1
    nt = split["narrator"] + split["both"]
    bt = split["belt"] + split["both"]
    return {"turns": n, "narratorToolTurns": nt, "beltDrivenTurns": bt,
            "narratorOnly": split["narrator"], "beltOnly": split["belt"], "both": split["both"], "none": split["none"],
            "planOnly": split["plan"], "planCommitTurns": pt, "actFirstTurns": af, "engineFlowTurns": flow, "unledgeredTurns": unl, "errorTurns": err, "castingTurns": _CASTING_TURNS.get(k, 0), "narratorToolRate": round(nt / n, 3) if n else None, "beltDrivenRate": round(bt / n, 3) if n else None}


from src import orwell_accuracy_report as _acc  # ORW-1252: stdlib-only module, the one implementation of the report

REDO_BELTS = _acc.REDO_BELTS
FALLBACK_LINE_BELT_PREFIXES = _acc.FALLBACK_LINE_BELT_PREFIXES
UNVOICED_BELT_MARKER = _acc.UNVOICED_BELT_MARKER
REMOVAL_SITES_COUNTED = _acc.REMOVAL_SITES_COUNTED
REMOVAL_SITES_NOT_COUNTED = _acc.REMOVAL_SITES_NOT_COUNTED
_strict_count = _acc.strict_count


def _ttfw_path() -> str:
    from src import orwell_ttfw
    return orwell_ttfw.jsonl_path()


def _report_from_rows(raw_rows: list, session: str | None = None) -> dict:
    return _acc.report_from_rows(raw_rows, session, _ttfw_path())


def accuracy_report(user: str | None, session: str | None = None) -> dict:
    """ORW-1252 - the season accuracy numbers of the turn contract, from the retained ledger rows (optionally one ``session``, the season's game session id).
    Numbers only, no thresholds. ``sentencesCut`` / ``repliesWithCuts`` / ``cutsByGuard``: text the guards removed from shown replies, at ``removalSitesCounted`` of
    ``removalSitesKnown`` known removal sites (a floor, see ``sentencesCutNote``); ``desyncTurns``; ``redoTurns`` / ``redoRate``; ``fallbackLineTurns``;
    ``unvoicedEngineEventTurns`` (the existing 'not voiced' re-ground belts; the share voiced the same turn is NOT measured, because the number of engine events in the
    player's room is not recorded, so ``voicedRate`` says so); ``ttfwMedianMs`` from the timing file (all users: it is not recorded per user); ``unreadableRows``.
    Rows written before a field existed count as zero for it."""
    with _FILE_LOCK:
        bucket = _load().get(_key(user))
    return _report_from_rows(bucket if isinstance(bucket, list) else [], session)


def accuracy_reports_all() -> list[tuple[str, str, dict]]:
    """ORW-1252: ``(user, season session, report)`` for every user and season in the retained ledger, oldest user key first."""
    with _FILE_LOCK:
        data = _load()
    return _acc.reports_all(data, _ttfw_path())


def _drain_pending_belts(user_key: str) -> dict[str, int]:
    """Pop (and return) the user's buffered belt fires. Caller holds no lock."""
    with _LOCK:
        return _PENDING_BELTS.pop(user_key, {}) or {}


def get_belt_totals(user: str | None) -> dict[str, int]:
    """Aggregate belt-fire counts for ``user``: the sum of ``beltsFired`` across the
    retained ring PLUS any still-buffered fires — the playtest-facing "how belt-reliant
    was this session" read. Per-user scoped; a missing/corrupt store answers {}."""
    k = _key(user)
    totals: dict[str, int] = {}
    with _FILE_LOCK:
        bucket = _load().get(k)
    with _LOCK:
        pending = dict(_PENDING_BELTS.get(k) or {})
        parked_b = dict(_PARKED_BELTS.get(k) or {})
    if isinstance(bucket, list):
        for e in bucket:
            if not isinstance(e, dict):
                continue
            for name, count in _clean_belt_map(e.get("beltsFired")).items():
                totals[name] = totals.get(name, 0) + count
    for name, count in _clean_belt_map(pending).items():
        totals[name] = totals.get(name, 0) + count
    for name, count in _clean_belt_map(parked_b).items():
        totals[name] = totals.get(name, 0) + count
    return totals


def _unexplained_gap(last_after: Any, before: int, desync: bool, stale: int, fe_writes: int) -> int:
    """The beatSeq gap between turns that nothing counted explains (0 when there is none). ONE rule, shared by `record_turn`'s
    alarm and by `peek_unexplained_gap`, so the async caller asks about exactly the gap the alarm would report."""
    if not (isinstance(last_after, int) and last_after > 0 and before > 0) or desync:
        return 0
    gap = before - last_after
    return gap if gap > stale + fe_writes else 0  # ORW-150: FE-owned writes (noteMessage, E22 fallback) explain part of the gap


def peek_unexplained_gap(user: str | None, *, beat_seq_before: Any, stale_rejections: Any = 0,
                         desync_detected: Any = False) -> dict | None:
    """ORW-439 - would `record_turn` raise the dropped-fold alarm for this turn? Pure peek: drains nothing, records nothing.

    The ledger is synchronous, but asking the engine WHY the counter moved is an async network call, so the turn path asks here first
    and does the call itself. Returns ``{since, before, gap, dispatched, counted, counted_writes}`` (``dispatched``: tool name -> calls this FE made between
    turns; ``counted``: the allowance `_unexplained_gap` subtracted; ``counted_writes``: the FE-write part of it) when the alarm would fire, else None."""
    try:
        k = _key(user)
        before = _clean_int(beat_seq_before)
        with _LOCK:
            last_after = _LAST_BEAT_AFTER.get(k)
            stale = _clean_int(stale_rejections) + (_PENDING_STALE.get(k, 0) or 0)
            fe = _PENDING_FE_WRITES.get(k, 0) or 0
            dispatched = dict(_WINDOW_DISPATCHED.get(k, {}))
        gap = _unexplained_gap(last_after, before, bool(desync_detected), stale, fe)
        if not gap:
            return None
        return {"since": last_after, "before": before, "gap": before - last_after, "dispatched": dispatched,
                "counted": stale + fe, "counted_writes": fe}
    except Exception:  # failsoft-ok: observability-only peek; None leaves the alarm exactly as it was
        return None


def classify_gap(info: dict, beat_log: Any) -> dict | None:
    """ORW-439 - name the cause of each bump in the gap, from the engine's `beatLog` answer. Pure; Vault-free (tool names + counters).

    ``counting-miss``: the log is complete and EVERY bump in the gap was caused by a tool this FE dispatched in the window (it was not
    counted, or it bumps more than once, or it committed after its call returned) - a bookkeeping miss, not a lost change.
    ``unexplained``: anything else (an "outside-a-tool-call" bump, a tool this FE did not dispatch, a truncated or incomplete log).
    Returns None when `beat_log` is not a usable answer (the caller then leaves the alarm exactly as before)."""
    if not isinstance(beat_log, dict) or not isinstance(beat_log.get("bumps"), list):
        return None
    since, before = _clean_int(info.get("since")), _clean_int(info.get("before"))
    bumps: list[dict] = []
    for b in beat_log["bumps"]:
        if not isinstance(b, dict) or isinstance(b.get("seq"), bool) or not isinstance(b.get("seq"), int):
            continue
        if since < b["seq"] <= before:
            names = _clean_names([b.get("tool")])
            bumps.append({"seq": b["seq"], "tool": names[0] if names else "?"})
    tools: dict[str, int] = {}
    for b in bumps:
        tools[b["tool"]] = tools.get(b["tool"], 0) + 1
    dispatched = info.get("dispatched") if isinstance(info.get("dispatched"), dict) else {}
    # ORW-1017: per tool, how many beats the engine said its calls committed (absent = not reported: the per-call cap applies).
    reported = {t[:-len(_BEATS_KEY)]: _clean_int(v) for t, v in dispatched.items() if str(t).endswith(_BEATS_KEY)}
    replayed = {t[:-len(_REPLAY_KEY)] for t in dispatched if str(t).endswith(_REPLAY_KEY)}  # ORW-1608: keyed repeats that came back with no count
    dispatched = {t: v for t, v in dispatched.items() if not str(t).endswith(_BEATS_KEY) and not str(t).endswith(_REPLAY_KEY)}
    complete = beat_log.get("truncated") is False and len(bumps) == before - since
    # The rule (deliberately conservative). Every tool T in the gap must be (a) NOT one the ledger already counts, (b) dispatched by
    # this FE in the window at least once, (c) within MAX_BUMPS_PER_DISPATCH bumps per dispatch. Bumps of counted tools are only
    # tolerated up to what the ledger counted (`counted_writes`) AND, per tool, up to the number of times this FE called that tool in
    # the window; the ledger's allowance plus the explained bumps must close the gap.
    problems: list[str] = []
    explained = 0
    counted_bumps = 0
    for t, n in sorted(tools.items()):
        calls = _clean_int(dispatched.get(t))
        if t in BUMPING_WRITES:
            counted_bumps += n
            # Per tool, not only in total: a counted write of THIS FE that landed without bumping must not lend its count to
            # a different counted tool that someone else sent (e.g. one noteMessage counted, a foreign moveTo in the gap).
            # ORW-1009: one dispatch may commit twice - the commit it earns, then the in-game-clock society tick that same commit
            # fires (the engine attributes both to the dispatching tool). So a counted tool may bump up to MAX_BUMPS_PER_DISPATCH per call.
            if t in reported:
                if n > reported[t] or calls <= 0:
                    problems.append(f"{t} x{n}, the engine reported {reported[t]} committed by this FE's {calls} call(s) in the window")
            elif t in replayed and calls > 0 and n <= _MAX_GAP_BUMPS:
                pass  # ORW-1608: a keyed repeat answered from the engine's cache; the first reply (and its count) never reached this FE
            elif n > calls * MAX_BUMPS_PER_DISPATCH:
                problems.append(f"{t} x{n}, this FE called it {calls} time(s) in the window (more than {MAX_BUMPS_PER_DISPATCH} per call)")
        elif t == _OUTSIDE_A_TOOL_CALL or calls <= 0:
            problems.append(f"{t} x{n} (not dispatched by this FE in the window)")
        elif t in reported:
            if n > reported[t]:
                problems.append(f"{t} x{n}, the engine reported {reported[t]} committed by this FE's {calls} call(s) in the window")
            else:
                explained += n
        elif t in replayed and n <= _MAX_GAP_BUMPS:
            explained += n  # ORW-1608: as above
        elif n > calls * MAX_BUMPS_PER_DISPATCH:
            problems.append(f"{t} x{n} from {calls} call(s) (more than {MAX_BUMPS_PER_DISPATCH} per call)")
        else:
            explained += n
    # ORW-1009: the bumps beyond what the ledger counted, from tools this FE dispatched, are the same-call tick commits: explained.
    same_call_extra = max(0, counted_bumps - _clean_int(info.get("counted_writes")))
    # An allowance that already covers the gap (a stale count) cannot also vouch for an extra bump: counted + extra must fit in the gap.
    # ORW-1017: where the engine reported the counted tools' commits, the allowance is the reported total, not a fixed cap per call.
    counted_in_gap = [t for t in tools if t in BUMPING_WRITES]
    extra_cap = _clean_int(info.get("counted_writes")) * (MAX_BUMPS_PER_DISPATCH - 1)
    if counted_in_gap and all(t in reported for t in counted_in_gap):
        extra_cap = max(0, sum(reported[t] for t in counted_in_gap) - _clean_int(info.get("counted_writes")))
    elif counted_in_gap and all(t in reported or t in replayed for t in counted_in_gap):
        extra_cap = _MAX_GAP_BUMPS  # ORW-1608: a counted tool's keyed repeat carried no count: how many beats it committed is unknown, so the reported cap cannot apply
    if same_call_extra > extra_cap or (same_call_extra and _clean_int(info.get("counted")) + same_call_extra > before - since):
        problems.append(f"counted tool(s) bumped {counted_bumps}, the ledger counted {_clean_int(info.get('counted_writes'))}")
    else:
        explained += same_call_extra
    if _clean_int(info.get("counted")) + explained < before - since:
        problems.append("the bumps the ledger counted plus the explained ones do not cover the gap")
    if complete and bumps and not problems:
        kind, note = "counting-miss", ""
        if same_call_extra and not any(t not in BUMPING_WRITES for t in tools):
            kind = "same-call-tick"  # ORW-1009: only counted tools, each committing again with its own society tick: nothing missed
    else:
        kind = "unexplained"
        note = ("the engine's log does not reach back that far" if beat_log.get("truncated") is not False
                else "the engine's log is missing bumps in the gap" if not complete
                else "not explained by this FE's own calls: " + "; ".join(problems))
    tools_out = {t: n for t, n in tools.items() if t not in BUMPING_WRITES}
    calls_out = {t: _clean_int(dispatched.get(t)) for t in tools_out}
    return {"kind": kind, "bumps": bumps[:_MAX_GAP_BUMPS], "tools": tools_out if kind in ("counting-miss", "same-call-tick") else tools,
            "calls": calls_out, "note": note, **({"more": True} if len(bumps) > _MAX_GAP_BUMPS else {})}  # review of #2757: say when the list was cut


def _describe_causes(expl: dict) -> str:
    parts = [f"seq {b['seq']} {b['tool']}" for b in expl.get("bumps", [])]
    return "; ".join(parts) + ("; ..." if expl.get("more") else "")  # only when bumps were really cut: exactly 16 is not "and more"


def _clean_gap_explanation(v: Any) -> dict | None:
    """Coerce a gap explanation to its bounded stored shape (kind + names + ints only), or None."""
    if not isinstance(v, dict) or v.get("kind") not in ("counting-miss", "same-call-tick", "unexplained"):
        return None
    bumps = []
    for b in (v.get("bumps") or [])[:_MAX_GAP_BUMPS]:
        if isinstance(b, dict):
            names = _clean_names([b.get("tool")])
            bumps.append({"seq": _clean_int(b.get("seq")), "tool": names[0] if names else "?"})
    return {"kind": v["kind"], "bumps": bumps, "tools": _clean_belt_map(v.get("tools")), "calls": _clean_belt_map(v.get("calls")),
            **({"more": True} if v.get("more") is True or len(v.get("bumps") or []) > _MAX_GAP_BUMPS else {})}


def record_turn(
    user: str | None,
    *,
    session: Any = None,
    turn_id: Any = None,
    beat_seq_before: Any = 0,
    beat_seq_after: Any = 0,
    tools_called: Any = None,
    nudges_fired: Any = 0,
    auto_backfills: Any = 0,
    desync_detected: Any = False,
    stale_rejections: Any = 0,
    idempotency_hits: Any = 0,
    belts_fired: Any = None,
    forced_choice: Any = None,
    turn_token: int | None = None,
    gap_explanation: Any = None,
    counters: Any = None,
) -> None:
    """Append one Vault-free per-turn sync record for ``user`` (``_current_user``-scoped),
    bounded by a per-user ring, and emit one structured ``[orwell]`` log line.

    Every argument is coerced to a small scalar / id / tool-name; message bodies,
    narration, casting answers, and any engine secret CANNOT be stored — that is a hard
    invariant, enforced by the coercion in ``_entry`` rather than by careful callers.
    Buffered ``note_belt_fire`` counts for the user are drained into the entry's
    ``beltsFired`` map (merged with any explicit ``belts_fired`` argument); buffered
    ``note_forced_choice`` attempts drain the same way into ``forcedChoice`` (T0-4).
    Errors are swallowed: ledgering must never hurt the app."""
    try:
        k = _key(user)
        end_turn(user, turn_token)  # ORW-435: the turn window closes here; later FE writes are between-turn writes
        # RC6 (write-durability): retain the DRAINED buffers so a failed durable write can RESTORE
        # them. `_drain_pending_belts` / `_drain_pending_stale` / `_drain_pending_forced` POP their
        # in-memory buffers here, but the persist below (`atomic_write_json`) can still raise — if it
        # does, these counts must go BACK into the buffers, not vanish, or the fold silently loses
        # this turn's belts/stale/forced-choice attempts.
        drained_ledger: dict = {}
        drained_belts = _drain_pending_belts(k)
        drained_stale = _drain_pending_stale(k)
        drained_forced = _drain_pending_forced(k)
        drained_fe_writes = _drain_pending_fe_writes(k)
        with _LOCK:
            drained_cuts = _PENDING_CUTS.pop(k, None) or {}
            drained_counters = _PENDING_COUNTERS.pop(k, None) or {}
            _LAST_DRAINED_COUNTERS[k] = dict(drained_counters)  # ORW-1309: the after-the-fact judge runs after this row is saved and still reads this turn's counters
        with _LOCK:
            drained_dispatch = _WINDOW_DISPATCHED.pop(k, None)  # ORW-439: the between-turn dispatch record is consumed with the other between-turn buffers
        expl = _clean_gap_explanation(gap_explanation)
        merged_belts = _clean_belt_map(belts_fired)
        for name, count in drained_belts.items():
            merged_belts[name] = merged_belts.get(name, 0) + count
        merged_forced = _clean_forced_map(forced_choice)
        for name, counts in drained_forced.items():
            e = merged_forced.setdefault(name, {"honored": 0, "ignored": 0})
            e["honored"] += counts.get("honored", 0)
            e["ignored"] += counts.get("ignored", 0)
        # S6b: fold every buffered `note_stale_rejection` into this turn's staleRejections so a
        # recordInteraction stale-drop is COUNTED here, not lost (it used to show staleRejections:0).
        eff_stale = _clean_int(stale_rejections) + drained_stale
        entry = _entry(
            session=session,
            turn_id=turn_id,
            beat_seq_before=beat_seq_before,
            beat_seq_after=beat_seq_after,
            tools_called=tools_called,
            nudges_fired=nudges_fired,
            auto_backfills=auto_backfills,
            desync_detected=desync_detected,
            stale_rejections=eff_stale,
            idempotency_hits=idempotency_hits,
            belts_fired=merged_belts,
            forced_choice=merged_forced,
        )
        entry["sentencesCut"] = sum(drained_cuts.values())  # ORW-1252: sentences the guards removed from this turn's reply
        entry["cutsByGuard"] = dict(drained_cuts)
        merged_counters = _clean_belt_map(counters)
        for _cn, _cc in drained_counters.items():
            merged_counters[_cn] = merged_counters.get(_cn, 0) + _cc
        _note_reading_misses(merged_counters, merged_belts)
        entry["counters"] = merged_counters  # ORW-1252: measurements, apart from beltsFired
        try:  # ORW-1259: the cut ledger's counts for this owner since the last row ({rule: {cuts, chars}}; rule names and numbers only)
            from src import guard_cuts as _gc
            drained_ledger = _gc.take_ledger(user, entry["session"])
            entry["cutLedger"] = dict(drained_ledger)
        except Exception:  # failsoft-ok: the ledger never blocks a row
            entry["cutLedger"] = {}
        if turn_token and entry["turnId"] in ("", entry["session"]):
            entry["turnId"] = f"{entry['session'][:60]}#{turn_token}"  # ORW-1225 (b): a real per-turn id; the caller passes the session id as turn_id
        # S6b beat-continuity check: the board must not move MORE than this turn's counted stale
        # rejections explain. `beatSeqBefore` should pick up where the last turn's `beatSeqAfter`
        # left off; a positive gap beyond `staleRejections` is an UNACCOUNTED board move — a fold
        # dropped without being counted (the A-S3 latent). Emit the same RED-eligible dropped-fold.
        # RC6 (write-durability): READ the baseline for the gap check, but DO NOT advance it yet — the
        # `_LAST_BEAT_AFTER` update moves to AFTER a confirmed durable write, or a write failure would
        # corrupt the next turn's baseline comparison (the board would look to have moved backwards).
        with _LOCK:
            last_after = _LAST_BEAT_AFTER.get(k)
        # Fire only when BOTH ends are real tracked beats (>0), so a 0/0 turn can neither raise a
        # false gap nor be measured against one. A positive gap beyond the counted stale rejections
        # is an unaccounted board move — the invisible dropped fold.
        #
        # RC6 verify fix (#1599): a between-turns gap is NOT proof of a dropped fold on THIS session. A
        # legitimate concurrent multi-window advance (another window/device drives the SAME game between
        # this window's turns — expected under ADR 0008/0012) moves the board with no fold lost here, and
        # the FE FLAGS that reconcile: it either counts the stale-beat 409(s) (`staleRejections`) or
        # stashes a re-ground (`desyncDetected`). So the gap is only "unaccounted" — a truly invisible
        # drop on this session's own turn — when the move was NEITHER counted NOR reconciled. Suppressing
        # on `desyncDetected` removes the cross-window false positive while still catching the genuine
        # A-S3 latent (an invisible drop leaves no stale count AND no desync signal). A real fold-bearing
        # drop still surfaces RED directly via `note_stale_rejection(dropped_fold=True)` at the drop site.
        gap = _unexplained_gap(last_after, entry["beatSeqBefore"], entry["desyncDetected"],
                               entry["staleRejections"], drained_fe_writes)
        if gap:
            gap = entry["beatSeqBefore"] - last_after
            reason = ("an unaccounted beatSeq gap between turns — the board moved "
                      "without this FE recording the write or reconciling a cross-window "
                      "advance")
            if expl is not None and expl["kind"] == "same-call-tick":
                # ORW-1009: a counted write committed again with the in-game-clock society tick it fires - the extra beat is deliberate
                # and recorded on the entry, never a lost fold. No alarm, no warning.
                entry["gapExplanation"] = expl
                logger.info("[orwell] sync-ledger: beatSeq moved %d between turns; %s", gap, _describe_causes(expl))
            elif expl is not None and expl["kind"] == "counting-miss":
                # ORW-439: the engine says every bump in the gap came from a tool this FE dispatched in the window - a counting miss
                # (a wrong list, a tool that bumps more than once, a commit after the call returned), not a lost change. Not RED;
                # one WARNING names the tool(s) and how many bumps each, and the entry carries it so a developer sees which list to fix.
                entry["gapExplanation"] = expl
                logger.warning("[orwell] sync-ledger: counting miss - beatSeq moved %d between turns, all from tools this FE dispatched "
                               "but does not count (fix the BUMPING_WRITES / NON_BUMPING_WRITES list or the tool): %s", gap, "; ".join(f"{t}: {n} bumps from {expl.get('calls', {}).get(t, 0)} call(s)" for t, n in sorted(expl["tools"].items())))
            else:
                if expl is not None:
                    entry["gapExplanation"] = expl
                    reason += f" [engine bump causes: {_describe_causes(expl)}]"
                _emit_dropped_fold(user, reason, beat_gap=gap, stale=entry["staleRejections"])
        try:
            with _FILE_LOCK:
                data = _load()
                bucket = data.get(k)
                if not isinstance(bucket, list):
                    bucket = []
                bucket.append(entry)
                if len(bucket) > _MAX_PER_USER:
                    bucket = bucket[-_MAX_PER_USER:]  # bounded — drop oldest
                data[k] = bucket
                atomic_write_json(str(LEDGER_PATH), data, indent=2)
        except Exception:
            # RC6 (write-durability): the durable write failed — RESTORE the drained belts + stale so
            # they fold into the NEXT turn instead of vanishing, and leave `_LAST_BEAT_AFTER` un-advanced
            # (the baseline stays at the last COMMITTED turn). Merge back (other threads may have buffered
            # new fires meanwhile). Then re-raise for the outer fail-soft handler to log-and-swallow.
            try:  # ORW-1259: the cut ledger counts go back too
                from src import guard_cuts as _gc2
                _gc2.restore_ledger(user, entry.get("session"), drained_ledger)
            except Exception:  # failsoft-ok
                pass
            with _LOCK:
                if drained_counters:
                    cb = _PENDING_COUNTERS.setdefault(k, {})
                    for _cn, _cc in drained_counters.items():
                        cb[_cn] = cb.get(_cn, 0) + _cc
                if drained_cuts:
                    rc = _PENDING_CUTS.setdefault(k, {})
                    for _g, _n in drained_cuts.items():
                        rc[_g] = rc.get(_g, 0) + _n
                if drained_fe_writes:
                    _PENDING_FE_WRITES[k] = _PENDING_FE_WRITES.get(k, 0) + drained_fe_writes
                if drained_dispatch:  # ORW-439: the dispatch record goes back with the FE-write count it explains
                    rb = _WINDOW_DISPATCHED.setdefault(k, {})
                    for _n, _c in drained_dispatch.items():
                        rb[_n] = rb.get(_n, 0) + _c
                if drained_stale:
                    _PENDING_STALE[k] = _PENDING_STALE.get(k, 0) + drained_stale
                if drained_belts:
                    bucket = _PENDING_BELTS.setdefault(k, {})
                    for name, count in drained_belts.items():
                        bucket[name] = bucket.get(name, 0) + count
                if drained_forced:
                    fbucket = _PENDING_FORCED.setdefault(k, {})
                    for name, counts in drained_forced.items():
                        e = fbucket.setdefault(name, {"honored": 0, "ignored": 0})
                        e["honored"] += counts.get("honored", 0)
                        e["ignored"] += counts.get("ignored", 0)
            raise
        # RC6 (write-durability): the write COMMITTED — now it is safe to advance the beat baseline.
        # Only baseline off a real (tracked, non-zero) beat — an untracked 0/0 turn (the inert spine
        # posture) must never seed a phantom gap for the next real turn.
        with _LOCK:
            _RECORDED[k] = _RECORDED.get(k, 0) + 1
        if entry["beatSeqAfter"] > 0:
            with _LOCK:
                _LAST_BEAT_AFTER[k] = entry["beatSeqAfter"]
        _log_line(k, entry)
    except Exception as e:  # pragma: no cover - defence in depth
        try:
            logger.debug("[orwell] sync-ledger record failed: %s", e)
        except Exception:
            pass


def amend_cut_ledger(user: str | None, turn_tok: Any, rule: str, chars: int) -> bool:
    """ORW-1259: add one cut ledger line's count straight into the user's LAST row, when that row is the turn named by ``turn_tok`` (``t<token>``): the save runs after the turn's row was written, and its
    lines (round-text mismatch, reasoning split) belong to that same turn. True when the row took it; False (nothing changed) when there is no such row. Never raises."""
    try:
        tok = str(turn_tok or "")
        if not tok.startswith("t") or not tok[1:].isdigit():
            return False
        with _FILE_LOCK:
            data = _load()
            bucket = data.get(_key(user))
            if not isinstance(bucket, list) or not bucket or not isinstance(bucket[-1], dict):
                return False
            last = bucket[-1]
            if not str(last.get("turnId") or "").endswith("#" + tok[1:]):
                return False
            cl = last.get("cutLedger")
            cl = dict(cl) if isinstance(cl, dict) else {}
            row = dict(cl.get(rule) or {"cuts": 0, "chars": 0})
            row["cuts"] = _clean_int(row.get("cuts")) + 1
            row["chars"] = _clean_int(row.get("chars")) + _clean_int(chars)
            cl[str(rule)[:_MAX_NAME_LEN]] = row
            last["cutLedger"] = cl
            atomic_write_json(str(LEDGER_PATH), data, indent=2)
        return True
    except Exception:  # failsoft-ok: the caller falls back to the pending ledger
        return False


def get_recent(user: str | None, limit: int = 50) -> list[dict]:
    """The user's most-recent ledger entries (newest last), capped at ``limit``.
    Strictly per-user: never returns another user's entries. A missing/corrupt store
    answers ``[]``."""
    try:
        n = int(limit)
    except (TypeError, ValueError):
        n = 50
    if n <= 0:
        return []
    with _FILE_LOCK:
        bucket = _load().get(_key(user))
    if not isinstance(bucket, list):
        return []
    return [e for e in bucket if isinstance(e, dict)][-n:]


# ORW-1021: the held-per-turn metric. The share of recent turns in which at least one reply guard held, cut or withheld something.
# One place for the numbers: the window is the ledger's own retained-turn cap, the alert line is 2 percent, and a sample smaller than the
# minimum never alarms (1 held turn of 10 is noise, not a rate).
HELD_PER_TURN_WINDOW = _MAX_PER_USER
HELD_PER_TURN_ALERT_SHARE = 0.02
HELD_PER_TURN_MIN_TURNS = 50
_HELD_IGNORED_RULES = ("round-text-mismatch",)   # a save-time disagreement, not a guard holding text back


def _guards_that_held(row: Any) -> set[str]:
    """The guard ids that held, cut or withheld something in one turn row (ids only, never text)."""
    out: set[str] = set()
    if not isinstance(row, dict):
        return out
    cbg = row.get("cutsByGuard")
    if isinstance(cbg, dict):
        out.update(str(g) for g, n in cbg.items() if _clean_int(n) > 0)
    cl = row.get("cutLedger")
    if isinstance(cl, dict):
        for rule, v in cl.items():
            if str(rule) not in _HELD_IGNORED_RULES and isinstance(v, dict) and _clean_int(v.get("cuts")) > 0:
                out.add(str(rule))
    if not out and _clean_int(row.get("sentencesCut")) > 0:
        out.add("unattributed")
    return out


def held_per_turn(rows: Any, *, window: int = HELD_PER_TURN_WINDOW, alert_share: float = HELD_PER_TURN_ALERT_SHARE,
                  min_turns: int = HELD_PER_TURN_MIN_TURNS) -> dict:
    """Pure over turn rows: ``{share, turns, held, byGuard, alert}`` for the last ``window`` rows. ``byGuard`` is turns held per guard id;
    ``alert`` is true only when ``turns >= min_turns`` and the share is strictly above ``alert_share``. Counts only."""
    clean = [r for r in (rows if isinstance(rows, (list, tuple)) else []) if isinstance(r, dict)]
    sample = clean[-int(window):] if int(window) > 0 else []
    by_guard: dict[str, int] = {}
    held = 0
    for r in sample:
        gs = _guards_that_held(r)
        if gs:
            held += 1
            for g in gs:
                by_guard[g] = by_guard.get(g, 0) + 1
    turns = len(sample)
    share = (held / turns) if turns else 0.0
    return {"share": round(share, 4), "turns": turns, "held": held, "byGuard": dict(sorted(by_guard.items())),
            "alertShare": alert_share, "minTurns": min_turns,
            "alert": bool(turns >= min_turns and share > alert_share)}


def get_held_per_turn(user: str | None) -> dict:
    return held_per_turn(get_recent(user, limit=HELD_PER_TURN_WINDOW))


# ORW-1249: the one check's pause line (the game state was unreadable, the check raised, or no plain line could be built: the player got no reply). The agent loop counts it on the turn's
# row (`counters`); the share over the same window as held-per-turn, with the same minimum sample, alarms strictly above 2 percent.
PAUSE_LINE_COUNTER = "one-check-pause"
PAUSE_LINE_ALERT_SHARE = 0.02


def pause_lines(rows: Any, *, window: int = HELD_PER_TURN_WINDOW, alert_share: float = PAUSE_LINE_ALERT_SHARE, min_turns: int = HELD_PER_TURN_MIN_TURNS) -> dict:
    """Pure over turn rows: ``{share, turns, paused, alert}`` for the last ``window`` rows. Counts only."""
    clean = [r for r in (rows if isinstance(rows, (list, tuple)) else []) if isinstance(r, dict)]
    sample = clean[-int(window):] if int(window) > 0 else []
    paused = sum(1 for r in sample if isinstance(r.get("counters"), dict) and _clean_int(r["counters"].get(PAUSE_LINE_COUNTER)) > 0)
    turns = len(sample)
    share = (paused / turns) if turns else 0.0
    return {"share": round(share, 4), "turns": turns, "paused": paused, "alertShare": alert_share, "minTurns": min_turns,
            "alert": bool(turns >= min_turns and share > alert_share)}


def get_pause_lines(user: str | None) -> dict:
    return pause_lines(get_recent(user, limit=HELD_PER_TURN_WINDOW))


def clear(user: str | None) -> None:
    """Drop the user's ledger (used by a full account/factory reset). Per-user scoped."""
    k = _key(user)
    with _LOCK:
        _PENDING_BELTS.pop(k, None)
        _PENDING_STALE.pop(k, None)
        _PENDING_FORCED.pop(k, None)
        _PENDING_FE_WRITES.pop(k, None)
        _PENDING_CUTS.pop(k, None)
        _PENDING_COUNTERS.pop(k, None)
        _WINDOW_DISPATCHED.pop(k, None)  # ORW-439
        _PARKED_BELTS.pop(k, None)
        _PARKED_FORCED.pop(k, None)
        _LAST_BEAT_AFTER.pop(k, None)
    with _FILE_LOCK:
        data = _load()
        if k in data:
            del data[k]
            atomic_write_json(str(LEDGER_PATH), data, indent=2)


def _log_line(user_key: str, entry: dict) -> None:
    """One structured ``[orwell]`` line per turn — picked up by the #406 LIVE root-logger
    ring for the admin viewer. Counts + ids + tool names only (no body)."""
    try:
        tools = ",".join(entry.get("toolsCalled") or []) or "-"
        belts = ",".join(f"{n}:{c}" for n, c in (entry.get("beltsFired") or {}).items()) or "-"
        # T0-4: attempt-counted forced-tool_choice outcomes, e.g. "advanceGame:h2/i1".
        forced = ",".join(
            f"{n}:h{c.get('honored', 0)}/i{c.get('ignored', 0)}"
            for n, c in (entry.get("forcedChoice") or {}).items()
        ) or "-"
        logger.info(
            "[orwell] sync-ledger turn user=%s session=%s turn=%s beat=%s→%s "
            "tools=[%s] nudges=%s backfills=%s desync=%s stale=%s idem=%s belts=[%s] forced=[%s] driver=%s flow=[%s] unledgered=%s",
            user_key,
            entry.get("session") or "-",
            entry.get("turnId") or "-",
            entry.get("beatSeqBefore"),
            entry.get("beatSeqAfter"),
            tools,
            entry.get("nudgesFired"),
            entry.get("autoBackfills"),
            entry.get("desyncDetected"),
            entry.get("staleRejections"),
            entry.get("idempotencyHits"),
            belts,
            forced,
            entry.get("drivenBy") or "-",
            ",".join(scheduled_flow_belts(entry.get("beltsFired"))) or "-",
            entry.get("unledgered") or "-",
        )
    except Exception:  # pragma: no cover
        pass
