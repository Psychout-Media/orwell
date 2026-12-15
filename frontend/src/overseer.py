"""Feature 0079 — the runtime loop overseer (the *reasoning* tier over the engine↔LLM loop).

Wide eyes, small hands. The boundary between the narration LLM and the deterministic engine is
*already* supervised today, but by brittle, scattered heuristics in ``agent_loop.py`` that
pattern-match **one symptom to one fixed action** and can't tell distinct root causes apart. This
module promotes that supervision into an overseer that is

  * **summoned only when needed** — :func:`should_assess` is the cheap, pure, deterministic
    **symptom-gate**: *wide across symptom TYPES* (so nothing real slips past) but *sparse in
    TIME* (a healthy turn trips nothing). Breadth is not frequency.
  * **wide-eyed on wake** — it reads ONLY the Vault-free telemetry carried in :class:`Signals`
    (never the Vault, never an outcome, never authored narration), diagnoses the **root cause**,
  * **small-but-RIGHT-handed** — and applies **exactly one** lever from the small fixed
    :data:`LEVERS` enum, or **surfaces and backs off** (``escalate``) when the right fix is
    outside the toolbox. The edge of the toolbox is the same line as the mandate wall: no lever
    authors content, decides an outcome, or reads/writes the Vault.

Two adapters sit behind :class:`OverseerPort` (mirroring ``NarrativePort`` / ``DeterministicNarrator``):

  * :class:`DeterministicOverseer` — the rule table (``_heuristic_verdict``); returns the heuristic
    verdict and **never calls a model**, so seeded UAT/BDD lanes stay byte-identical. It is the
    ONLY source of the lever the runtime dispatches (ORW-1238, see :func:`decide_verdict`).
  * :class:`LlmOverseer` — a model-backed verdict class. The runtime no longer lets it choose a
    lever (a sampled reply gave different levers for identical telemetry); the model is used only
    as an optional, default-off explanation for the admin log (``ORWELL_OVERSEER_EXPLAIN``).
    **Fail-soft**: on any error / out-of-contract reply it falls back to the deterministic verdict.

Governed by ADR 0003 (error-correct the model's *omissions*, never author content) and ADR 0005
(act only on the **open set**; the **closed set** stays engine-dictated). Every public method
swallows its own errors and degrades to a safe default — nothing raises into the caller.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Optional, Protocol

# The SMALL FIXED lever set — "small hands". Each lever is the correct fix for one diagnosable
# failure mode and is mandate-safe BY CONSTRUCTION: every action here is one the FE already
# pulls, validated downstream by the MCP boundary + the 0031 checkpoint. No lever authors
# content, decides an outcome, or reads/writes the Vault. A proposed lever OUTSIDE this tuple is
# rejected (the urge for a bigger hand is the signal to ``escalate``, never a missing tool).
LEVERS = ("hold", "nudge", "force-advance", "propose-record", "reinject-delta", "escalate")

# The verdict levels — MUST equal log_rings._OVERSEER_LEVELS so record_overseer accepts them.
LEVELS = ("observation", "action", "anomaly", "escalation")

# Feature 0080 — the 3-state runtime-overseer mode (extends 0079's binary toggle):
#   'off'    — the deterministic floor stands; the loop runs exactly as before.
#   'shadow' — the 0079 behavior: the overseer diagnoses + LOGS, the inline guardrails still act.
#   'active' — the 0080 behavior: the overseer's verdict DRIVES the correction (LIVE-only; the
#              deterministic guardrails are the fail-soft floor underneath). **DEFAULT** since the
#              owner ruling 2026-07-13 — the overseer (mark-met / gap-repair / advance-nudge) is
#              sparse and ships on. Its lever always comes from the fixed rule table
#              (``_heuristic_verdict``), never from a model reply (ORW-1238). (This is NOT the 0081
#              LLM faithfulness judge, which rides its own `faithfulness_mode()` dial and is active
#              by default — see ``faithfulness.py``.)
OVERSEER_MODES = ("off", "shadow", "active")

# The truthy spellings of the legacy ORWELL_OVERSEER env flag (its presence ⇒ 'shadow').
_TRUTHY = ("1", "true", "yes", "on")


def overseer_mode() -> str:
    """Feature 0080 — resolve the 3-state runtime-overseer mode (one of :data:`OVERSEER_MODES`).

    Settings-first, fail-soft. Resolution order (the first that yields a value wins):
      1. settings ``overseer_mode`` — if it is one of :data:`OVERSEER_MODES`;
      2. else the legacy settings ``overseer_enabled`` — if present: ``True`` → ``'shadow'``,
         ``False`` → ``'off'`` (the 0079 toggle still works untouched);
      3. else the env ``ORWELL_OVERSEER_MODE`` — if it is one of :data:`OVERSEER_MODES`;
      4. else the legacy env ``ORWELL_OVERSEER`` — truthy (``1``/``true``/``yes``/``on``) →
         ``'shadow'``, present-but-non-truthy (``0``/``false``/``off``…) → ``'off'`` (an explicit
         operator value still wins over the default in BOTH directions);
      5. else ``'active'`` — the shipped default (owner ruling 2026-07-13): the rule-table
         overseer (its lever is fixed by rule; a model only explains, when asked) is on unless something above explicitly says otherwise. Only a
         TRULY-UNSET config reaches here.

    A broken settings read degrades to the env path (steps 3–4) and NEVER raises into the loop —
    config must never crash the turn."""
    # 1) + 2) — the settings tier (the admin UI control). A broken read drops to the env path.
    try:
        from src.settings import get_setting, is_setting_overridden
        # Only an EXPLICITLY-saved value wins. ``overseer_mode`` lives in DEFAULT_SETTINGS purely so the
        # admin /api/auth/settings route (allowlisted to DEFAULT_SETTINGS) can persist it; its DEFAULT
        # value there (now "active", for the Settings UI) must NOT shadow the env/step-5 resolution, so
        # we honor it only when the operator ACTUALLY saved a value (the is_setting_overridden gate).
        if is_setting_overridden("overseer_mode"):
            mode = get_setting("overseer_mode", None)
            if isinstance(mode, str) and mode in OVERSEER_MODES:
                return mode
        legacy = get_setting("overseer_enabled", None)
        if legacy is not None:
            return "shadow" if bool(legacy) else "off"
    except Exception:
        pass
    # 3) the explicit 3-state env knob.
    env_mode = os.getenv("ORWELL_OVERSEER_MODE")
    if env_mode is not None and env_mode.strip().lower() in OVERSEER_MODES:
        return env_mode.strip().lower()
    # 4) the legacy binary env flag: truthy ⇒ shadow; PRESENT-but-non-truthy ⇒ off. An explicit
    #    ORWELL_OVERSEER value is an operator choice, so it still wins over the step-5 default in BOTH
    #    directions — a `false`/`0`/`off` keeps the overseer off ("anyone who set off keeps it").
    raw = os.getenv("ORWELL_OVERSEER")
    if raw is not None:
        return "shadow" if raw.strip().lower() in _TRUTHY else "off"
    # 5) the default — ACTIVE (owner ruling 2026-07-13): ship the rule-table overseer (lever fixed by rule, model only explains) on
    #    by default. Only a truly-unset config reaches here; every explicit dial above still wins.
    #    ORW-1310 (TC-4.10): on a non-production deployment the unset default is SHADOW (it logs the levers it would pull and pulls none), the same dev-measurement switch the
    #    after-reply extractors use (`shadow_extract.enabled`: follows ORWELL_DEPLOYMENT, an explicit setting wins), so a dev season reads what the overseer would have done.
    #    Production is unchanged (active). ships-off: production keeps the overseer until a dev season reads zero unhandled levers (the removal slice).
    try:
        from src import shadow_extract as _sx
        if _sx.enabled():
            return "shadow"
    except Exception:  # failsoft-ok: the shipped default stands
        pass
    return "active"


_EXPLAIN_ENV = "ORWELL_OVERSEER_EXPLAIN"


def overseer_explain_enabled() -> bool:
    """ORW-1238 — whether a model is asked to EXPLAIN the overseer's verdict in the admin log.

    Default OFF (env ``ORWELL_OVERSEER_EXPLAIN`` truthy: ``1``/``true``/``yes``/``on``). The model's
    reply only supplies explanation text; it never chooses the lever. Off ⇒ no model call at all."""
    try:
        return os.getenv(_EXPLAIN_ENV, "").strip().lower() in _TRUTHY
    except Exception:
        return False


async def decide_verdict(signals: "Signals", llm_fn=None, *, timeout: float = 12.0) -> Optional["Verdict"]:
    """ORW-1238 — the verdict whose lever the runtime dispatches/logs.

    The level, kind and LEVER always come from the fixed rule table (``DeterministicOverseer``).
    When :func:`overseer_explain_enabled` and an ``llm_fn`` is supplied, the model is asked for a
    one-line explanation, which is appended to the diagnosis text only. A model error, timeout or
    odd reply changes nothing. With explain off, ``llm_fn`` is never called."""
    verdict = DeterministicOverseer().assess(signals)
    if verdict is None or llm_fn is None or not overseer_explain_enabled():
        return verdict
    try:
        import asyncio
        import inspect
        helper = LlmOverseer(llm_fn)
        raw = llm_fn(helper.build_prompt(signals))
        if inspect.isawaitable(raw):
            raw = await asyncio.wait_for(raw, timeout=timeout)
        parsed = LlmOverseer._extract_json(raw) or {}
        note = parsed.get("diagnosis")
        if isinstance(note, str) and note.strip():
            return Verdict(level=verdict.level, kind=verdict.kind, lever=verdict.lever,
                           diagnosis=f"{verdict.diagnosis} [model note: {note.strip()[:300]}]")
    except Exception:
        pass
    return verdict


def overseer_enabled() -> bool:
    """Feature 0079 runtime overseer — DEFAULT ACTIVE since the owner ruling 2026-07-13 (was
    opt-in/default-off). Back-compat shim over the 0080 3-state :func:`overseer_mode`: enabled iff
    the mode is not ``'off'`` (i.e. ``'shadow'`` or ``'active'``). The admin Settings dial and the
    ``ORWELL_OVERSEER`` env fallback still resolve exactly as in 0079 (they flow through
    :func:`overseer_mode`'s legacy branches, and an explicit ``off`` still disables). Fail-soft: a
    broken settings read degrades to the env var (config must never raise into the loop)."""
    return overseer_mode() != "off"


def dispatch_lever(verdict, actions: dict) -> dict:
    """Feature 0080 ``active``-mode dispatch seam — route a :class:`Verdict` to the caller's
    deterministic action for its lever.

    ``actions`` maps ``{lever_name -> zero-arg callable}`` where each callable PERFORMS the
    deterministic, engine-triggering action (the existing inline guardrail path) and returns a
    truthy "applied" signal. This function looks up ``verdict.lever`` and INVOKES its callable —
    nothing else.

    **Trigger-only by construction (the mandate boundary, §7):** it only *invokes* the caller's
    callable; it NEVER computes an outcome, a magnitude, or any content — the engine still owns all
    of that. The overseer decides *whether/when to pull*, never *what*.

    Returns ``{'lever': str, 'applied': bool, 'reason': str}``:
      * ``'hold'`` (or a ``None``/garbage verdict, or no action provided for the lever) →
        ``applied=False`` (a no-op, with a reason).
      * **Fail-soft:** a callable that raises → ``applied=False`` (the error is swallowed, never
        propagated — the deterministic floor catches the symptom next).
    """
    # A None / garbage verdict (no usable lever) — nothing to dispatch.
    lever = getattr(verdict, "lever", None)
    if not isinstance(lever, str) or lever not in LEVERS:
        return {"lever": str(lever) if lever is not None else "", "applied": False,
                "reason": "no lever to dispatch"}
    # 'hold' is the deliberate no-op (logged as an observation upstream).
    if lever == "hold":
        return {"lever": lever, "applied": False, "reason": "hold — no action"}
    # No action wired for this lever this turn — a no-op, not an error.
    action = actions.get(lever) if isinstance(actions, dict) else None
    if action is None:
        return {"lever": lever, "applied": False, "reason": "no action provided for lever"}
    try:
        applied = bool(action())   # TRIGGER-ONLY: invoke the caller's deterministic action.
        return {"lever": lever, "applied": applied,
                "reason": "applied" if applied else "action declined"}
    except Exception as e:
        # Fail-soft: a raising action never propagates — the deterministic floor still stands.
        return {"lever": lever, "applied": False, "reason": f"{type(e).__name__}: {e}"}


# ── the model-wiring detection seam (owner directive 2026-07-12) ──────────────────────────
#
# The PROD-blocker class the 0079 Signals never covered: an ENRICHMENT no-model failure
# ("no model resolved for the cast-genesis/-identity/-authoring call class" — the strict 0116
# ledger). It is not per-turn loop telemetry, so it doesn't ride Signals; instead the failure
# LEDGER is the signal (the same list the admin health payload surfaces as
# `enrichment.failures`), and the assessment reports through the overseer's EXISTING channel
# (`log_rings.record_overseer` → the "Overseer (live)" admin log). Read-only + fail-soft:
# it diagnoses and reports; the actual resolution is the endpoint_resolver single-endpoint
# auto-default (which the diagnosis probes), never a new lever.

_ENRICH_ASSESS_DEBOUNCE_S = 120.0
_last_enrich_assess: dict = {}  # user_key -> monotonic-ish wall time of the last assessment


def assess_enrichment_health(user=None, *, force: bool = False) -> Optional[dict]:
    """Notice + diagnose the enrichment no-model failure class for ``user``.

    Consumes the strict-policy failure ledger (the health payload's `enrichment.failures`
    signal); when a no-model failure is on record, probes whether the default/utility chain
    resolves a model RIGHT NOW (the single-endpoint auto-default fires inside
    ``endpoint_resolver.resolve_endpoint`` when the designation is missing/dangling) and
    reports through ``log_rings.record_overseer``:

      * resolvable  → an ``action``/``model-wiring`` entry naming the model that now resolves
        (the auto-default/fallback applied the fix — the next casting/authoring attempt runs);
      * unresolvable → an ``escalation``/``model-wiring`` entry carrying the operator's
        ONE-STEP fix (set a default provider endpoint + model in Settings → Models).

    Debounced per user (a 6-class refusal burst logs once); ``force=True`` bypasses the
    debounce (tests / an explicit admin probe). Returns a small verdict dict
    ``{detected, resolvable, diagnosis, model?}`` or ``None`` (no signal / debounced).
    Fail-soft: never raises into a caller."""
    try:
        import time as _t
        key = str(user) if user else "default"
        if not force:
            last = _last_enrich_assess.get(key)
            if last is not None and (_t.time() - last) < _ENRICH_ASSESS_DEBOUNCE_S:
                return None
        _last_enrich_assess[key] = _t.time()

        from src import enrichment_policy
        no_model = [f for f in enrichment_policy.failures(user)
                    if "no model" in str(f.get("reason", "")).lower()]
        if not no_model:
            return None

        resolved_model = None
        try:
            from src.endpoint_resolver import resolve_endpoint
            url, model, _h = resolve_endpoint("utility", owner=user)
            if not (url and model):
                url, model, _h = resolve_endpoint("default", owner=user)
            if url and model:
                resolved_model = model
        except Exception:
            resolved_model = None

        try:
            from src import log_rings
        except Exception:
            log_rings = None  # pragma: no cover - defensive

        if resolved_model:
            diagnosis = (
                f"enrichment ledger shows {len(no_model)} no-model failure(s), but the "
                f"default-endpoint chain now resolves '{resolved_model}' (configured default / "
                "single-endpoint auto-default) — the next game-creation or authoring attempt "
                "will run; no operator action needed")
            if log_rings is not None:
                log_rings.record_overseer("action", "model-wiring", diagnosis,
                                          lever="hold", ok=True, user=user)
            return {"detected": True, "resolvable": True, "model": resolved_model,
                    "diagnosis": diagnosis}

        diagnosis = (
            f"enrichment ledger shows {len(no_model)} no-model failure(s) and NO language model "
            "resolves for the enrichment call classes — no enabled provider endpoint with an API "
            "key is configured. One-step fix: set a default provider endpoint + chat model in "
            "Settings → Models, then retry game creation")
        if log_rings is not None:
            log_rings.record_overseer("escalation", "model-wiring", diagnosis,
                                      lever="escalate", ok=False, user=user)
        return {"detected": True, "resolvable": False, "diagnosis": diagnosis}
    except Exception:
        # The watcher must never hurt the flow that tripped it.
        return None


@dataclass(frozen=True)
class Signals:
    """The Vault-free per-turn telemetry the gate and the overseer read. Structural facts only —
    loop phase, tool-call tallies, the 0065 sync result, the 0065 beatSeq before/after — NEVER
    the Vault, an outcome, or a narration body. The overseer cannot leak what it never receives.
    """

    in_advance_phase: bool = False        # loop parked at an advance gate
    play_quiet: bool = False              # the turn was a lull (engagement signal)
    engaged_scene: bool = False           # an engaged player<->NPC scene happened this turn
    recorded_interaction: bool = False    # did recordInteraction fire this turn
    desync: bool = False                  # a 0065 desync / 409 stale-beat was flagged
    io_error: bool = False                # an engine I/O error/stall this turn
    beat_seq_before: Optional[int] = None
    beat_seq_after: Optional[int] = None
    progression_tool_called: bool = False  # advanceGame/submitDecision fired this turn
    tool_skip_streak: int = 0             # repeated tool-skip pattern this session


@dataclass(frozen=True)
class Verdict:
    """The overseer's conclusion: a level, a short symptom/correction token, a one-line diagnosis,
    and exactly one lever from :data:`LEVERS`. All fields are Vault-free tokens — they hand off
    straight to ``log_rings.record_overseer``."""

    level: str    # one of LEVELS
    kind: str     # short symptom/correction token (e.g. "stall", "gap-repair")
    diagnosis: str
    lever: str    # one of LEVERS
    confident: bool = True


# ── the sparse symptom-gate (the *when*) ──────────────────────────────────────────


def _beats_stalled_equal(signals: "Signals") -> bool:
    """True iff both beat values are present and equal — the 0065 ``beatSeq`` did not move when
    it should have. Absent/unequal ⇒ not a stall (we never invent one)."""
    before, after = signals.beat_seq_before, signals.beat_seq_after
    return before is not None and after is not None and before == after


def should_assess(signals: "Signals") -> bool:
    """The SPARSE symptom-gate: cheap, pure, deterministic; wide across symptom TYPES, sparse in
    TIME. ``True`` only when a structural symptom is present; a healthy turn trips nothing. It is
    the cheap structural *precondition*, NOT the fuzzy judgment the overseer makes on wake.

    Trips on ANY of:
      * an advance-phase lull the model did not progress;
      * an engaged player↔NPC scene that recorded nothing (the 0055 condition);
      * a flagged desync / 409 stale-beat;
      * an engine I/O error or stall;
      * ``beatSeq`` that did not move at an advance phase the model did not progress;
      * a repeated tool-skip pattern (≥3 this session).
    """
    try:
        if signals.in_advance_phase and signals.play_quiet and not signals.progression_tool_called:
            return True
        if signals.engaged_scene and not signals.recorded_interaction:
            return True
        if signals.desync:
            return True
        if signals.io_error:
            return True
        if (
            signals.in_advance_phase
            and _beats_stalled_equal(signals)
            and not signals.progression_tool_called
        ):
            return True
        if signals.tool_skip_streak >= 3:
            return True
        return False
    except Exception:
        # Fail-soft: a malformed Signals must never raise into the loop. A gate that cannot
        # decide stays silent (the deterministic floor still stands underneath).
        return False


# ── the port + the deterministic stub (the *what*) ────────────────────────────────


class OverseerPort(Protocol):
    def assess(self, signals: "Signals") -> Optional["Verdict"]: ...


def _heuristic_verdict(signals: "Signals") -> "Verdict":
    """Map each symptom to its ONE right lever (wide eyes, small hands). Precedence is by
    mandate weight: a missed social fold (the core consequence loop, mandate #1/#4) before a
    drifted read, before an engine fault, before a pure pacing stall, before a watch-only
    tool-skip streak. A symptom that woke the gate but warrants no action ⇒ observation/hold.
    Every branch yields a lever in :data:`LEVERS`."""
    # gap-repair: an engaged scene that folded nothing — propose a constrained record so the
    # social play moves the hidden weights. The ENGINE still owns the magnitude.
    if signals.engaged_scene and not signals.recorded_interaction:
        return Verdict(
            level="action",
            kind="gap-repair",
            diagnosis="engaged scene recorded nothing; proposing a constrained record",
            lever="propose-record",
        )
    # drifted read: the model's view diverged from the board — re-inject the stateDelta (fix the
    # INPUT, never the output).
    if signals.desync:
        return Verdict(
            level="action",
            kind="desync",
            diagnosis="model read drifted from the board; re-injecting the state delta",
            lever="reinject-delta",
        )
    # engine fault: an I/O error/stall is out of the overseer's hands — surface and back off.
    if signals.io_error:
        return Verdict(
            level="anomaly",
            kind="io-error",
            diagnosis="engine I/O error or stall; surfacing to health and backing off",
            lever="escalate",
        )
    # pacing stall: parked at an advance phase with quiet play / an unmoved beatSeq and no
    # progression call — nudge the deterministic advance (we TRIGGER it, never author it).
    if signals.in_advance_phase and not signals.progression_tool_called and (
        signals.play_quiet or _beats_stalled_equal(signals)
    ):
        return Verdict(
            level="action",
            kind="stall",
            diagnosis="model skipped the advance at a lull; nudging the deterministic advance",
            lever="nudge",
        )
    # watch-only: a repeated tool-skip pattern is notable but not yet actionable on its own.
    if signals.tool_skip_streak >= 3:
        return Verdict(
            level="anomaly",
            kind="tool-skip",
            diagnosis=f"repeated tool-skip pattern ({signals.tool_skip_streak}x this session)",
            lever="hold",
        )
    # assessed, but nothing to do — hold, and log WHY.
    return Verdict(
        level="observation",
        kind="lull",
        diagnosis="symptom present but no action warranted; holding",
        lever="hold",
    )


class DeterministicOverseer:
    """The stub adapter — returns the heuristic verdict and NEVER calls a model (seeded UAT/BDD
    lanes wire this, so they never hit the network and stay byte-identical). It maps each symptom
    to its one right lever; a symptomless turn ⇒ ``None`` (no wake, no log line)."""

    def assess(self, signals: "Signals") -> Optional["Verdict"]:
        try:
            if not should_assess(signals):
                return None
            return _heuristic_verdict(signals)
        except Exception as _err:
            # #1599: the heuristic self-erroring is a genuine guard failure — be LOUD (RED +
            # WARN), never a silent swallow. Still fail-soft to the benign hold verdict.
            try:
                from src import log_rings as _lr
                _lr.record_soft_failure("overseer:heuristic-error", _err, corrected="hold")
            except Exception:
                pass
            # Fail-soft: the supervisor must never crash the loop. A safe, do-nothing verdict.
            return Verdict(
                level="observation",
                kind="overseer-error",
                diagnosis="overseer self-error; holding",
                lever="hold",
            )


class LlmOverseer:
    """The reasoning tier — an injected ``llm_fn`` does the wide-eyes diagnosis over the Vault-free
    telemetry in :class:`Signals` ONLY (no narration body ever enters the prompt) and proposes one
    lever from :data:`LEVERS`. **Fail-soft**: on any error, unparseable reply, or out-of-contract
    field (a level outside :data:`LEVELS` or a lever outside :data:`LEVERS`), it returns the
    ``fallback`` (or a :class:`DeterministicOverseer`) verdict. A model reply can NEVER introduce a
    lever outside the enum — that path is rejected and the deterministic floor stands.
    """

    def __init__(self, llm_fn, fallback: Optional[OverseerPort] = None):
        self._llm_fn = llm_fn
        self._fallback: OverseerPort = fallback or DeterministicOverseer()

    # -- prompt construction (Vault-free: Signals scalars ONLY) --------------------

    def _telemetry(self, signals: "Signals") -> dict:
        """The Vault-free telemetry dict handed to the model — structural facts only, built from
        the :class:`Signals` fields. No narration, no outcome, no Vault content can enter here."""
        return {
            "in_advance_phase": bool(signals.in_advance_phase),
            "play_quiet": bool(signals.play_quiet),
            "engaged_scene": bool(signals.engaged_scene),
            "recorded_interaction": bool(signals.recorded_interaction),
            "desync": bool(signals.desync),
            "io_error": bool(signals.io_error),
            "beat_seq_before": signals.beat_seq_before,
            "beat_seq_after": signals.beat_seq_after,
            "progression_tool_called": bool(signals.progression_tool_called),
            "tool_skip_streak": int(signals.tool_skip_streak),
        }

    def _prompt(self, signals: "Signals") -> str:
        return (
            "You are the runtime overseer of the engine<->LLM loop. Read ONLY this Vault-free "
            "telemetry, diagnose the root cause, and pick EXACTLY ONE lever from this fixed set: "
            f"{list(LEVERS)}. You may never author content, decide an outcome, or read the Vault; "
            "if the right fix is outside the lever set, choose \"escalate\". Reply with a single "
            'JSON object: {"level": one of '
            f"{list(LEVELS)}, "
            '"kind": "<short token>", "diagnosis": "<one line>", "lever": "<one lever>"}.\n'
            "TELEMETRY:\n" + json.dumps(self._telemetry(signals), sort_keys=True)
        )

    # -- reply parsing (strict: out-of-contract => fallback) -----------------------

    @staticmethod
    def _extract_json(text: str) -> Optional[dict]:
        """Parse the first JSON object out of the model reply. ``None`` if there is none / it is
        not an object — which routes the caller to the deterministic fallback."""
        if not isinstance(text, str):
            return None
        try:
            obj = json.loads(text)
            return obj if isinstance(obj, dict) else None
        except Exception:
            pass
        # Tolerate prose around the JSON: take the outermost {...} span and try once.
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            try:
                obj = json.loads(text[start : end + 1])
                return obj if isinstance(obj, dict) else None
            except Exception:
                return None
        return None

    def build_prompt(self, signals: "Signals") -> str:
        """Public alias of the Vault-free prompt builder, so the live async hook can drive the model
        call itself (await) and still use the EXACT same telemetry-only prompt as assess()."""
        return self._prompt(signals)

    def verdict_from_reply(self, raw, signals: "Signals") -> Optional["Verdict"]:
        """Turn a model reply into a Verdict, STRICTLY. An unparseable reply or any out-of-contract
        field (a level outside LEVELS or a lever outside LEVERS — the model can NEVER widen the hand)
        routes to the deterministic fallback. Exposed alongside build_prompt so the async live hook
        reuses the identical validation as the sync assess() path."""
        try:
            parsed = self._extract_json(raw)
            if not parsed:
                return self._fallback.assess(signals)

            level = parsed.get("level")
            lever = parsed.get("lever")
            kind = parsed.get("kind")
            diagnosis = parsed.get("diagnosis")

            # Strict contract check. A reply that proposes a lever OUTSIDE LEVERS (or a level
            # outside LEVELS, or with missing/non-string tokens) is rejected — the model can
            # never widen the hand; the deterministic verdict stands instead.
            if level not in LEVELS or lever not in LEVERS:
                return self._fallback.assess(signals)
            if not isinstance(kind, str) or not isinstance(diagnosis, str):
                return self._fallback.assess(signals)

            return Verdict(
                level=level,
                kind=kind,
                diagnosis=diagnosis,
                lever=lever,
            )
        except Exception:
            try:
                return self._fallback.assess(signals)
            except Exception:
                return None

    def assess(self, signals: "Signals") -> Optional["Verdict"]:
        try:
            if not should_assess(signals):
                return None
            raw = self._llm_fn(self._prompt(signals))
            return self.verdict_from_reply(raw, signals)
        except Exception as _err:
            # #1599: a genuine judge model-call error is the reasoning guard going down — be LOUD
            # (RED + WARN), never a silent swallow. Still fail-soft to the deterministic floor.
            # (An unparseable/out-of-contract reply does NOT raise — verdict_from_reply routes it
            # to the floor without an exception, so it never reaches here and is not flagged.)
            try:
                from src import log_rings as _lr
                _lr.record_soft_failure("overseer:judge-call-failed", _err,
                                        corrected="deterministic-floor")
            except Exception:
                pass
            # Any error in the model call / parse path -> the deterministic floor.
            try:
                return self._fallback.assess(signals)
            except Exception:
                return None
