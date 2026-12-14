"""Issue #544 — the AI-driven half of the 0063 diversity floor (the 2026-06-23 owner ruling). The FE
producer-LLM PROPOSES each houseguest's DESCRIPTIVE identity facets — heritage/ethnicity, gender
presentation, orientation, disclosure, age — targeting real U.S.-population minority rates, and writes
them BACK to the engine. The ENGINE validates + REPAIRS the whole-cast proposal against the proportional
targets already in `diversityConstants.ts`, so even a lazy/biased/monochrome model can never skew the cast.

    engine pre-seeds the player-INDEPENDENT cast + returns the Vault-free roster (preSeedCast)
      → THIS module: the producer-LLM proposes the cast's identity facets to U.S. rates (cohering with
        each houseguest's name / hometown / vocation / age)
      → recordCastIdentity writes them back; the engine VALIDATES/REPAIRS/FOLDS them (re-grounding skin
        tone from the final heritage) — the engine stays the source of truth
      → only THEN does deep authoring (orwell_cast_authoring) run, so the authored look + secrets read the
        AI-seeded heritage; and portraits read the finished store. (pipeline order: identity → author → shoot.)

THE HARD BOUNDARY (anti-sycophancy #3): this proposes ONLY descriptive identity — NEVER a hidden game
weight. Each NPC's seeded Day-1 read of the player + competition leans stay engine-owned (the juryReach
calibration depends on the engine's net-zero-balanced seed). AI drives WHO the houseguests are; the engine
drives the MATH of how they play.

Design: the orchestrator (`seed_cast_identity`) takes INJECTED `llm_fn` + `write_fn`, so the whole pipeline
is unit-testable without a live model or engine. `kickoff_identity` wires the real deps and runs it in the
BACKGROUND — game start never blocks on it. A missing model leaves the engine's deterministic weighted deal
(PR #527) standing (graceful degradation). A FAILED model call or an unusable reply is retried a few times with
backoff (ORW-1471, bounded by the ``_IDENTITY_*`` constants below, and cancelled with the caller's own timeout)
before the engine's deal stands, and the failure is RECORDED naming which thing happened (model call failed, reply
unusable, write-back failed or refused), never a silent no-op. This module never seals anything; the engine owns
the wall + the guarantee.

NONBINARY (ORW-1471): the prompt gives the model the real age-specific rates, not an allowance. The ENGINE decides
whether a cast has a nonbinary houseguest and who, on its own seeded sub-stream (src/engine/diversity.ts); a
proposal of nonbinary is accepted only for a houseguest the engine's roll allows.

ORIENTATION (ORW-1499): the same shape. The prompt quotes Gallup's real LGBTQ+ rates by age; the ENGINE rolls each
houseguest's orientation on them on its own seeded sub-stream, accepts a proposed non-straight word only for a
houseguest the roll allows, and lets the floor (MIN_QUEER) lift a cast that rolls fewer than two.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Awaitable, Callable, Optional

try:  # the structured logger if present; a no-op stand-in keeps this importable in isolation
    from loguru import logger
except Exception:  # pragma: no cover
    class _L:  # minimal fallback
        def info(self, *a, **k): pass
        def warning(self, *a, **k): pass
        def debug(self, *a, **k): pass
    logger = _L()


# ── the recognized facet vocabulary (mirrors src/engine/diversityConstants.ts) ─────────────────────────
# The ENGINE is the authority — it ignores anything it doesn't recognize and repairs the distribution — so
# this vocabulary only shapes the prompt + a light FE pre-filter. Keep it in sync with the engine pools.
_HERITAGES = (
    # BIPOC (the engine grounds skin tone from these)
    "Black American", "Nigerian American", "Caribbean American", "Mexican American", "Puerto Rican",
    "Dominican American", "Chinese American", "Filipino American", "Korean American",
    "South Asian American", "Vietnamese American", "Native American", "Middle Eastern American",
    "multiracial",
    # non-BIPOC
    "Irish American", "Italian American", "Polish American", "German American", "Greek American",
    "Scandinavian American",
)
_GENDERS = ("man", "woman", "nonbinary")
_ORIENTATIONS = ("straight", "gay", "lesbian", "bisexual", "queer", "pansexual")

_MIN_AGE = 21  # the engine's AGE_ELIGIBILITY_FLOOR; a sub-floor age is dropped (engine keeps the seeded age)

# ORW-1471: the real U.S. nonbinary rates the prompt quotes (mirrors NONBINARY_* in src/engine/diversityConstants.ts, which is the
# authority: the engine rolls on them). Source: Pew Research Center, 10,188 U.S. adults, May 2022 -
# https://www.pewresearch.org/short-reads/2022/06/07/about-5-of-young-adults-in-the-u-s-say-their-gender-is-different-from-their-sex-assigned-at-birth/
# The 30-to-49 and 50-and-older figures are trans AND nonbinary together, so they are upper bounds for nonbinary alone.
_NONBINARY_PCT_UNDER_30 = 3.0
_NONBINARY_OR_TRANS_PCT_30_TO_49_UPPER_BOUND = 1.6
_NONBINARY_OR_TRANS_PCT_50_PLUS_UPPER_BOUND = 0.3

# ORW-1499: the real U.S. LGBTQ+ rates by age the prompt quotes (mirrors LGBTQ_RATE_* in src/engine/diversityConstants.ts, which is
# the authority: the engine rolls each houseguest's orientation on them). Source: Gallup, 2025 data, published 2026-02-16 -
# https://news.gallup.com/poll/702206/lgbtq-identification-holds.aspx
_LGBTQ_PCT_OVERALL = 9
_LGBTQ_PCT_UNDER_30 = 23
_LGBTQ_PCT_30_TO_49 = 10
_LGBTQ_PCT_50_PLUS_UPPER_BOUND = 3

# ORW-1471: the model call is retried with backoff before the engine's deal stands. Small and local on purpose: another lane (ORW-1470)
# is building a shared retry helper (frontend/src/orwell_retry_policy.py); this module should adopt it when it lands.
_IDENTITY_MAX_ATTEMPTS = 3          # the first call plus two retries
_IDENTITY_BACKOFF_BASE_S = 2.0      # wait before the 2nd attempt
_IDENTITY_BACKOFF_FACTOR = 2.0      # each later wait is this many times the last
_IDENTITY_BACKOFF_CAP_S = 8.0       # no single wait is longer than this
# No new attempt starts once this much wall time has passed since the first call began. The create-time belt wraps the whole step in its
# own 90 s backstop (tool_implementations._GENESIS_WALL_CLOCK_BACKSTOP_S) and the prewarm/kickoff runs are background, so game start never
# waits on this beyond the budget those callers already hold; the window keeps the retries well inside that backstop.
_IDENTITY_RETRY_WINDOW_S = 45.0


# ── the producer-framed identity prompt (descriptive identity ONLY — never a game weight) ──────────────
#
# We tell the model to MATCH actual U.S.-population minority rates across race/ethnicity, gender, sex, and
# sexuality (the owner's words), and to make each houseguest's identity COHERE with their name, hometown,
# vocation, and age. The engine repairs the distribution regardless, but a good seed makes the cast vary
# game-to-game and read as real people. NOTHING about hidden weights / the player is in this prompt.
_SYSTEM = (
    "You are a Big Brother CASTING PRODUCER assigning each houseguest's real-life DESCRIPTIVE IDENTITY so "
    "the cast reflects the actual United States. Output STRICT JSON only (no prose around it): an object "
    "mapping each houseguest's id to an object with these OPTIONAL keys:\n"
    '  "ethnicity": their heritage / cultural background, chosen from this list EXACTLY: '
    + ", ".join(_HERITAGES) + ".\n"
    '  "genderPresentation": one of "man", "woman", "nonbinary".\n'
    '  "orientation": their sexuality as one word, "straight" for most people. A word must FIT the genderPresentation you give that same houseguest: '
    '"gay" fits a man or a woman, "lesbian" a woman, and "bisexual", "queer" and "pansexual" fit anyone (a nonbinary houseguest is "queer", "bisexual" or "pansexual"). '
    'A word that contradicts the presentation is changed by the engine to one that fits ("lesbian" for a man becomes "gay"; "gay" or "lesbian" for a nonbinary houseguest becomes "queer").\n'
    '  "out": true if their orientation is publicly known, false if they hold it privately (only matters '
    "for a non-straight orientation).\n"
    f'  "age": an integer age, at least {_MIN_AGE}.\n'
    "MATCH REAL U.S. POPULATION RATES across the WHOLE cast — race/ethnicity, gender, sex, and sexuality: "
    "the cast should be majority non-BIPOC but with a realistic minority of Black, Hispanic/Latino, Asian, "
    "and other heritages (about 40% BIPOC overall); roughly balanced men and women; mostly straight with a "
    "realistic LGBTQ+ minority at the rate for each person's age (below); and a "
    "spread of ages (mostly 20s-30s with a genuine handful in their 40s+). Do NOT make a monochrome or quota "
    "cast — make it look like a real American crew.\n"
    # ORW-1499: the real orientation rates by age (the engine rolls on these; a proposal is a word, not a vote).
    f"SEXUALITY follows real U.S. rates by age (Gallup, 2025): {_LGBTQ_PCT_OVERALL:g}% of adults overall are LGBTQ+; "
    f"{_LGBTQ_PCT_UNDER_30:g}% of adults under 30, {_LGBTQ_PCT_30_TO_49:g}% at ages 30 to 49, and "
    f"{_LGBTQ_PCT_50_PLUS_UPPER_BOUND:g}% or less at 50 and older. So in a 15-person cast about 2 or 3 houseguests "
    "are not straight, mostly the younger ones; everyone else is \"straight\". The engine makes the final call from "
    "its own seeded roll of these rates: a non-straight orientation is accepted only for a houseguest the roll "
    "allows, and for one the roll allows your word (gay, lesbian, bisexual, queer, pansexual) is kept.\n"
    # ORW-1471: the real rates, not an allowance (an allowance reads as a target: 10 of 11 saved casts had a nonbinary houseguest).
    f"NONBINARY is rare and MOST CASTS HAVE NONE. Real U.S. rates (Pew Research Center, 2022): about "
    f"{_NONBINARY_PCT_UNDER_30:g}% of adults under 30 are nonbinary; at ages 30 to 49 at most "
    f"{_NONBINARY_OR_TRANS_PCT_30_TO_49_UPPER_BOUND:g}%, and at 50 and older at most "
    f"{_NONBINARY_OR_TRANS_PCT_50_PLUS_UPPER_BOUND:g}%, are nonbinary or transgender, so a nonbinary houseguest "
    "aged 50 or older is almost never right. At these rates about 3 casts in 10 at most have one nonbinary "
    "houseguest, and in most casts nobody is. Propose \"nonbinary\" for at most one houseguest, only when it "
    "genuinely fits that person; give everyone else \"man\" or \"woman\". The engine makes the final call from "
    "its own seeded roll of these rates and declines a proposal the roll does not allow.\n"
    "COHERE each houseguest's identity with their NAME, HOMETOWN, VOCATION, and AGE in the roster (a name, "
    "a region, a job, a life-stage that fit the heritage and the person). Vary it widely across the cast. "
    "Assign every houseguest in the roster. JSON only."
)


def build_identity_messages(cast: list[dict]) -> list[dict]:
    """The producer prompt for the WHOLE cast. Seeds the LLM with each houseguest's PUBLIC roster facets
    (id + name + the public origin facts) and NOTHING about the player — the cast identity is proposed
    independently of the player (anti-sycophancy, mandate #3). Returns chat messages for the utility model."""
    roster = []
    for n in (cast or []):
        hid = n.get("id")
        if not hid or hid == "player":
            continue
        roster.append({
            k: n.get(k)
            for k in ("id", "name", "age", "vocation", "hometown", "archetype", "demeanor")
            if n.get(k) is not None
        })
    user = (
        "Assign descriptive identity to this cast so it reflects the real United States. Build FROM each "
        "roster entry (name / hometown / vocation / age) — never contradict it.\n"
        f"Roster: {json.dumps(roster, ensure_ascii=False)}\n"
        "Return the id->facets JSON now (match U.S. population rates across the whole cast)."
    )
    return [{"role": "system", "content": _SYSTEM}, {"role": "user", "content": user}]


def _first_json_object(s: str) -> Optional[dict]:
    """Decode the FIRST COMPLETE (balanced) JSON object in ``s``, scanning from the first ``{`` with
    ``raw_decode`` (which decodes exactly ONE value and STOPS at its end). This is the fix for the
    gender-drop bug: the identity utility model sometimes emits its object TWICE (``{obj}{obj}``), and
    the old brittle first-``{``→last-``}`` SLICE spliced that into ``{obj}{obj}`` — invalid JSON — so
    ``json.loads`` raised, the whole parse collapsed to ``None`` → ``{}``, ``recordCastIdentity`` was
    never called, and the engine's post-genesis gender re-cohere (#1140) never ran, shipping the stale
    floor gender for 8/15 houseguests. ``raw_decode`` from the first ``{`` yields the FIRST object of a
    ``{obj}{obj}`` reply. Chatter/garbage that fails to decode at a ``{`` is skipped by advancing to the
    next ``{`` and retrying."""
    decoder = json.JSONDecoder()
    idx = s.find("{")
    while idx != -1:
        try:
            obj, _end = decoder.raw_decode(s, idx)
        except ValueError:
            idx = s.find("{", idx + 1)
            continue
        if isinstance(obj, dict):
            return obj
        # Decoded a valid non-object value at this `{` (unreachable — `{` opens an object) — keep looking.
        idx = s.find("{", idx + 1)
    return None


def _extract_json(text: str) -> Optional[dict]:
    """Pull the first COMPLETE JSON object out of the model's reply (tolerant of ```json fences, leading/
    trailing chatter, AND a model that emits its object twice — ``{obj}{obj}``). Prefers a fenced block
    when present, else scans the whole reply. Robust by construction — never a first-``{``→last-``}`` slice
    (which corrupts a doubled/concatenated object into invalid JSON; see ``_first_json_object``)."""
    if not text:
        return None
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fenced:
        obj = _first_json_object(fenced.group(1))
        if obj is not None:
            return obj
    return _first_json_object(text)


def parse_identity_facets(text: str, valid_ids: set[str]) -> dict:
    """Parse the LLM reply into a recordCastIdentity ``facets`` map, keeping ONLY recognized values for
    KNOWN houseguest ids. A light FE pre-filter mirroring the engine's validation (the engine repairs the
    distribution regardless, so this is best-effort): an unknown heritage/orientation/gender, a sub-floor
    age, or an unknown id is dropped. Returns ``{}`` when nothing usable was proposed (the floor stands)."""
    obj = _extract_json(text)
    if obj is None:
        return {}
    out: dict = {}
    for raw_id, raw in obj.items():
        hid = str(raw_id)
        if hid not in valid_ids or hid == "player" or not isinstance(raw, dict):
            continue
        one: dict = {}
        eth = raw.get("ethnicity")
        if isinstance(eth, str) and eth.strip() in _HERITAGES:
            one["ethnicity"] = eth.strip()
        gp = raw.get("genderPresentation")
        if isinstance(gp, str) and gp.strip() in _GENDERS:
            one["genderPresentation"] = gp.strip()
        orientation = raw.get("orientation")
        if isinstance(orientation, str) and orientation.strip() in _ORIENTATIONS:
            one["orientation"] = orientation.strip()
        if isinstance(raw.get("out"), bool):
            one["out"] = raw["out"]
        age = raw.get("age")
        if isinstance(age, (int, float)) and not isinstance(age, bool) and int(age) >= _MIN_AGE:
            one["age"] = int(age)
        if one:
            out[hid] = one
    return out


# ORW-480: ages come from the REAL age distribution of reality-competition casts (cast_ages.json: American Big Brother 11-26 and Survivor
# 36-39, 41-48, 465 contestants aged 21+), not from the writer. The identity writer's favourite ages (twenties, then 46 and 47 at the floor of
# an old band) are ignored. Each houseguest takes the stratum the genesis deal already dealt that slot (the same stratum the name era was
# chosen from) and an age drawn uniformly inside it from a stream seeded by the season seed; without a seed (tests, a cast of unknown
# origin) the strata are drawn at the real frequencies from a stream seeded by the cast itself. Nothing is pulled toward a band edge.


def _age_strata() -> list:
    """[(lo, hi, count)] strata of the real distribution (the genesis table, which a test pins to cast_ages.json)."""
    from src.orwell_cast_genesis import GENESIS_AGE_BANDS
    return list(GENESIS_AGE_BANDS)


def spread_ages(facets: dict, cast: list, seed=None) -> dict:
    """Return `facets` with every houseguest's age dealt from the real distribution (see above). Pure and deterministic."""
    import random
    import zlib
    ids = [str(n.get("id")) for n in (cast or []) if n.get("id") and n.get("id") != "player"]
    if not ids or not facets:
        return facets
    strata = _age_strata()
    if seed is not None:
        from src.orwell_cast_genesis import assign_genesis_slots
        slots = assign_genesis_slots(int(seed), len(ids))
        bands = [(int(sl["ageLo"]), int(sl["ageHi"])) for sl in slots]
        key = f"{int(seed)}:identity:ages"
    else:
        key = "|".join(f"{n.get('id')}:{n.get('name')}:{n.get('age')}" for n in (cast or []))
        brng = random.Random(zlib.crc32((key + ":strata").encode("utf-8")))
        total = sum(c for _, _, c in strata)
        bands = []
        for _ in ids:
            r = brng.randrange(total)
            for lo, hi, c in strata:
                r -= c
                if r < 0:
                    bands.append((lo, hi))
                    break
    rng = random.Random(zlib.crc32(key.encode("utf-8")))
    out = {h: dict(v) for h, v in facets.items()}
    for h, (lo, hi) in zip(ids, bands):
        out.setdefault(h, {})["age"] = rng.randint(lo, hi)
    return out


# ── the orchestrator (injectable — fully unit-testable) ────────────────────────

LlmFn = Callable[[list[dict]], Awaitable[str]]
WriteFn = Callable[[dict], Awaitable[dict]]


class IdentityResult(int):
    """How many houseguests had a facet applied (an ``int``, so every caller that reads the count is unchanged), carrying WHICH
    thing happened (ORW-1471): ``outcome`` is one of ``applied``, ``no-cast``, ``model-call-failed``, ``model-reply-unusable``,
    ``write-back-failed``, ``write-back-refused``, ``write-back-applied-none``; ``attempts`` counts model calls made; ``detail`` is
    a short reason."""
    outcome: str
    attempts: int
    detail: str

    def __new__(cls, applied: int, outcome: str, attempts: int, detail: str = ""):
        self = super().__new__(cls, applied)
        self.outcome, self.attempts, self.detail = outcome, attempts, detail
        return self

    @property
    def applied(self) -> int:
        return int(self)


def _backoff_s(retry_number: int) -> float:
    """The wait before retry number ``retry_number`` (1 = the first retry): base, base*factor, ... capped."""
    return min(_IDENTITY_BACKOFF_CAP_S, _IDENTITY_BACKOFF_BASE_S * (_IDENTITY_BACKOFF_FACTOR ** (retry_number - 1)))


async def seed_cast_identity(cast: list[dict], llm_fn: LlmFn, write_fn: WriteFn, seed=None, *,
                             sleep=None, clock=None) -> IdentityResult:
    """Propose the WHOLE cast's identity in ONE call → parse → write back (recordCastIdentity). Returns how many houseguests had a
    facet applied (per the engine's Vault-free ``applied`` count), or 0, as an ``IdentityResult`` that also says what happened.
    Best-effort: any failure leaves the engine's deterministic deal in place (graceful degradation).

    A model call that RAISES, or whose reply has nothing usable in it, is retried with backoff (at most
    ``_IDENTITY_MAX_ATTEMPTS`` calls, waits ``_backoff_s``, and no new attempt once ``_IDENTITY_RETRY_WINDOW_S`` of wall time has
    passed) before the engine's deal stands. A failed or refused write-back is NOT retried here (that is the engine's answer, not
    the model's). ``sleep`` / ``clock`` are injectable so a test needs no real waiting.

    The PLAYER is skipped (only the player's profile is human-authored). The engine owns the wall + the
    realism GUARANTEE (validate/repair); this only proposes + forwards. No player identity is threaded in —
    the cast identity is proposed player-independently (anti-sycophancy, mandate #3)."""
    valid_ids = {str(n.get("id")) for n in (cast or []) if n.get("id") and n.get("id") != "player"}
    if not valid_ids:
        return IdentityResult(0, "no-cast", 0)
    sleep = sleep or asyncio.sleep
    clock = clock or time.monotonic
    started = clock()
    attempts = 0
    outcome, detail = "model-call-failed", ""
    facets: dict = {}
    while attempts < _IDENTITY_MAX_ATTEMPTS:
        if attempts:
            wait = _backoff_s(attempts)
            if (clock() - started) + wait > _IDENTITY_RETRY_WINDOW_S:
                logger.warning(f"[cast-identity] no retry: the {_IDENTITY_RETRY_WINDOW_S:g}s retry window would pass")
                break
            logger.info(f"[cast-identity] retry {attempts} of {_IDENTITY_MAX_ATTEMPTS - 1} after {wait:g}s ({outcome})")
            await sleep(wait)
        attempts += 1
        try:
            text = await llm_fn(build_identity_messages(cast))
        except Exception as e:  # failsoft-ok: handled-by-terminal (run_identity records which thing happened: model call failed, after how many attempts)
            logger.warning(f"[cast-identity] llm failed (attempt {attempts}): {e}")
            outcome, detail = "model-call-failed", f"{type(e).__name__}: {e}"[:200]
            continue
        facets = parse_identity_facets(text or "", valid_ids)
        if facets:
            break
        logger.debug(f"[cast-identity] nothing usable proposed (attempt {attempts})")
        outcome, detail = "model-reply-unusable", "the reply held no recognized facet for any houseguest"
    if not facets:
        logger.debug("[cast-identity] keeping the engine's seeded deal")
        return IdentityResult(0, outcome, attempts, detail)
    facets = spread_ages(facets, cast, seed)  # ORW-480: the final ages come from the real age distribution, not from the writer
    try:
        res = await write_fn(facets)
    except Exception as e:  # failsoft-ok: handled-by-terminal (run_identity records which thing happened: the write-back failed)
        logger.warning(f"[cast-identity] write-back failed: {e}")
        return IdentityResult(0, "write-back-failed", attempts, f"{type(e).__name__}: {e}"[:200])
    if not (isinstance(res, dict) and res.get("accepted")):
        _reason = res.get("reason") if isinstance(res, dict) else f"non-dict result ({type(res).__name__})"
        logger.warning(f"[cast-identity] write-back not accepted: {_reason or 'accepted=false'}")
        return IdentityResult(0, "write-back-refused", attempts, str(_reason or "accepted=false")[:200])
    applied = int(res.get("applied") or 0)
    logger.info(f"[cast-identity] seeded identity for {applied} houseguest(s) after {attempts} model call(s)")
    return IdentityResult(applied, "applied" if applied else "write-back-applied-none", attempts)


# ── the live wiring (best-effort, background; graceful no-op when no model) ─────

async def _resolve_llm_fn(owner: Optional[str]) -> Optional[LlmFn]:
    """Reuse the shared utility-LLM resolver (background-safe, image-model-filtered, token-metered) the cast-authoring driver uses. Returns None when no usable text model resolves.
    ORW-1477 (I5): a resolver that CRASHES is no longer the same as "no model": the crash raises with its cause, so the retry policy tries it again and the record names it."""
    try:
        from src.orwell_cast_authoring import _resolve_llm_fn as _shared
    except Exception as e:
        raise RuntimeError(f"resolver-import-failed: {type(e).__name__}") from e
    return await _shared(owner)


_LAST: dict = {}  # (owner, seed) -> (outcome, attempts, detail) of the last try, for the failure record (ids and codes only)


class NoModelResolved(RuntimeError):
    """ORW-1477 (I5): no usable text model resolved; its name is the cause the retry record carries."""


IDENTITY_KIND = "cast-identity"          # ORW-1477: the retry-list kind for the identity stage (item = the season seed)
LEDGER_KIND = "cast-identity-ledger"     # ORW-1477 (I8): the warm-ledger write that did not stick


# ORW-480: which season seed's identity the model has already applied, per user. The interview-time warm runs the identity step once; when it fails (an
# outage) nothing ran it again, so the engine's dealt genders, heritages and ages stood next to names the writer chose later.
_APPLIED: dict = {}


def applied_for(owner: Optional[str], seed) -> bool:
    if str(owner or "") in _APPLIED and _APPLIED[str(owner or "")] == seed:
        return True
    try:  # ORW-1205: durable across a restart (the in-memory map above is lost on one)
        from src import orwell_warm_ledger
        return orwell_warm_ledger.step_done(owner, seed, orwell_warm_ledger.IDENTITY)
    except Exception as e:  # ORW-1477 (I8): the in-memory answer stands for now, but the failed read is recorded (it was silent)
        _record_ledger_failure("read", e, owner, seed)
        return False


def _record_ledger_failure(what: str, e: BaseException, owner, seed) -> None:
    try:
        from src import log_rings
        log_rings.record_soft_failure(f"cast-identity:warm-ledger-{what}", f"{type(e).__name__}", corrected=None, outcome=(log_rings.OUTCOME_PENDING if what == "write" else None), user=owner, item=str(seed))
    except Exception as _e:  # failsoft-ok: the recorder itself must never break the step
        logger.debug(f"[cast-identity] ledger record failed: {_e}")


def mark_applied(owner: Optional[str], seed) -> None:
    _APPLIED[str(owner or "")] = seed
    try:
        from src import orwell_warm_ledger
        orwell_warm_ledger.mark_step(owner, seed, orwell_warm_ledger.IDENTITY)
    except Exception as e:  # ORW-1477 (I8): the ledger write did not stick: it goes on the persisted retry list (the worker marks it again), and the failure is recorded
        _record_ledger_failure("write", e, owner, seed)
        try:
            from src import orwell_retry_policy as RP
            RP.enqueue(LEDGER_KIND, owner, str(seed), payload={"seed": seed}, reason=type(e).__name__)
        except Exception as _e:  # failsoft-ok: nothing more can be done here; the failure above is recorded
            logger.debug(f"[cast-identity] ledger retry listing failed: {_e}")


async def ensure_identity(cast: list[dict], owner: Optional[str], seed=None, *, run=None) -> int:
    """The create-time belt for the identity step: run it when this season's cast has none applied yet (the warm failed), so the model's gender, heritage and
    age proposal cohere with the names genesis wrote. Returns how many houseguests were applied (0 when already applied or when it failed again)."""
    if applied_for(owner, seed):
        return 0
    try:
        return int(await (run or run_identity)(cast, owner, seed=seed) or 0)
    except Exception as e:  # failsoft-ok: handled-by-terminal (run_identity records a failed seed loudly under the strict policy)
        logger.warning(f"[cast-identity] create-time identity failed: {e}")
        return 0


async def _identity_once(cast: list[dict], owner: Optional[str], *, write: Optional[WriteFn], seed) -> int:
    """One real attempt: resolve, propose, write back. Raises (a named cause) or returns 0 when it did not get applied, so the retry policy tries again."""
    llm_fn = await _resolve_llm_fn(owner)
    if llm_fn is None:
        raise NoModelResolved("no model resolved")
    from src import orwell_engine

    async def _write(facets: dict) -> dict:
        return await orwell_engine.record_cast_identity(facets, user=owner)

    result = await seed_cast_identity(cast, llm_fn, write or _write, seed)
    outcome = getattr(result, "outcome", "unknown")  # ORW-1471: which thing happened; a stand-in that returns a plain count carries no outcome
    _LAST[(str(owner or ""), str(seed))] = (outcome, getattr(result, "attempts", 0), getattr(result, "detail", ""))
    return result


async def run_identity(cast: list[dict], owner: Optional[str], *,
                       write: Optional[WriteFn] = None, seed=None) -> int:
    """Seed the cast's identity until it is right (ORW-1477, the shared policy of ORW-1470): the resolver, the proposal and the write-back are tried again at once and
    then after growing waits; a step still failing is put on the persisted retry list (the engine's deterministic floor stands meanwhile) and recorded as an OPEN fault,
    never swallowed. Under the `soft` enrichment policy a missing model stays the legacy quiet no-op (no retry, returns 0). No player identity is threaded in: the cast
    identity is proposed player-independently."""
    strict = False
    try:
        from src import enrichment_policy
        strict = enrichment_policy.is_strict()
    except Exception:  # failsoft-ok: no policy module means the legacy quiet behaviour
        strict = False
    if not strict:
        try:
            if await _resolve_llm_fn(owner) is None:
                logger.debug("[cast-identity] no utility model — keeping the seeded floor")
                return 0
        except Exception as e:  # failsoft-ok: soft policy keeps the legacy quiet floor; the cause is logged
            logger.debug(f"[cast-identity] resolver failed under the soft policy: {e}")
            return 0
    from src import orwell_retry_policy as RP

    async def _call(_note):
        return await _identity_once(cast, owner, write=write, seed=seed)

    out = await RP.run_with_retry(_call, step="cast-identity:run", check=lambda v: None if (v or getattr(v, "outcome", "") == "no-cast") else (getattr(v, "outcome", None) or "seeded-nothing"), owner=owner, item=str(seed),
                                  defer=RP.Defer(kind=IDENTITY_KIND, owner=owner, item=str(seed), payload={"seed": seed}, substitute="engine-identity-floor"))
    applied = int(out.value or 0) if out.ok else 0
    if applied:
        mark_applied(owner, seed)
    elif strict and cast:
        _o, _n, _d = _LAST.get((str(owner or ""), str(seed)), ("unknown", 0, ""))
        enrichment_policy.record_failure(
            owner, "cast-identity", f"cast-identity seeding applied nothing: {_o} after {_n} model call(s); it is on the retry list",
            detail=f"{_d}; the engine's deal stands until the retry succeeds, and the failure is loud + ledgered".lstrip("; "))
    return applied


async def _redo_identity(owner, item, payload) -> None:
    """ORW-1477: the retry-list handler for the identity stage. Re-reads the cast the way the create-time belt does and runs ONE attempt; returns when applied (the worker closes
    the item), raises RetryFailure while it is still failing. No game running: the item no longer applies."""
    from src import orwell_engine, orwell_retry_policy as RP
    seed = (payload or {}).get("seed")
    if applied_for(owner, seed):
        return
    state = await orwell_engine.get_game_state(user=owner)
    if isinstance(state, dict) and state.get("started") is False:
        raise RP.Obsolete()
    roster = await orwell_engine.pre_seed_cast(seed=seed, user=owner)
    house = roster.get("house") if isinstance(roster, dict) else None
    if not house:
        raise RP.RetryFailure("no-cast")
    try:
        applied = await _identity_once(house, owner, write=None, seed=seed)
    except Exception as e:
        raise RP.RetryFailure(type(e).__name__) from e
    if not applied:
        raise RP.RetryFailure("seeded-nothing")
    mark_applied(owner, seed)


async def _redo_ledger_mark(owner, item, payload) -> None:
    """ORW-1477 (I8): mark the identity step done in the warm ledger again."""
    from src import orwell_warm_ledger
    orwell_warm_ledger.mark_step(owner, (payload or {}).get("seed"), orwell_warm_ledger.IDENTITY)


def _register() -> None:
    from src import orwell_retry_policy as RP
    RP.register_handler(IDENTITY_KIND, _redo_identity)
    RP.register_handler(LEDGER_KIND, _redo_ledger_mark)


_register()


async def _run_then(then: Callable[[], None], owner, seed) -> None:
    """ORW-1477 (I7): the hook that starts deep authoring after the identity step. A hook that raises used to be swallowed, so authoring was skipped without a trace. It is now
    tried again (the shared policy); a hook still failing is recorded as an open fault naming it (it has no retry-list handler: the hook is an in-process closure)."""
    from src import orwell_retry_policy as RP

    async def _call(_note):
        then()
        return True
    await RP.run_with_retry(_call, step="cast-identity:then-hook", owner=owner, item=str(seed))


def kickoff_identity(cast: list[dict], owner: Optional[str],
                     then: Optional[Callable[[], None]] = None,
                     write: Optional[WriteFn] = None, seed=None) -> None:
    """Fire-and-forget: seed the cast's AI-driven identity in the background BEFORE deep authoring (so the
    authored look + secrets read the AI-seeded heritage, and the engine has re-grounded skin tone), then
    call `then` (e.g. the authoring kickoff) REGARDLESS of success — so authoring + portraits still run from
    the engine's deterministic floor if the model was unavailable. Never blocks game start; never raises.

    Synchronous from the engine's perspective: identity → author → shoot is the pipeline ORDER, but each
    stage is best-effort and the engine's floor makes every stage degrade gracefully on a missing model."""
    import asyncio

    async def _runner():
        try:
            await run_identity(cast, owner, write=write, seed=seed)
        except Exception as e:  # pragma: no cover - defensive
            # ORW-1477 (I7): run_identity records and lists its own failures; if it DID raise (an un-wrapped seam), the run goes on the persisted retry list and the cause is recorded.
            logger.warning(f"[cast-identity] background run failed: {type(e).__name__}")
            try:
                from src import orwell_retry_policy as RP
                RP.defer_now("cast-identity:background-run-failed", type(e).__name__, kind=IDENTITY_KIND, owner=owner, item=str(seed), payload={"seed": seed}, substitute="engine-identity-floor")
            except Exception as _e:  # pragma: no cover — failsoft-ok: recorder-self
                logger.debug(f"[cast-identity] listing failed: {_e}")
        finally:
            if then is not None:
                await _run_then(then, owner, seed)
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_runner())
    except RuntimeError:
        # No running loop (e.g. a sync caller / test) — run to completion synchronously, then chain.
        try:
            __import__("src.llm_core", fromlist=["run_isolated"]).run_isolated(_runner())
        except Exception:
            if then is not None:
                then()
