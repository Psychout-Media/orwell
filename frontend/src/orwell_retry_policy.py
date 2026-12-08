"""ORW-1470 - the one failure policy for casting steps: a failed step is tried again until it is right.

Kevin, 2026-12-04: "If something fails it doesn't fail and avoid. It must fail and retry." Before this module every casting
stage chose its own floor (a seeded brief, the engine's name, an unchecked photo) and the floor ended the story. This is the
shared answer, in two parts.

1. ``run_with_retry`` - what a stage wraps a model call, a check or an image step in. A failed attempt is tried again at once
   with a corrective message that names the failure (``IMMEDIATE_RETRIES``), then again after growing waits with jitter
   (``BACKOFF_RETRIES``; each wait is capped at ``BACKOFF_CAP_S``). The whole inline phase stops at ``INLINE_BUDGET_S`` so game
   start never waits longer than that. If the step is still failing, the caller puts its substitute in place and the item goes
   on the persisted retry list (the ``defer`` argument does both the listing and the record).

2. The persisted retry list - items whose real step has not yet succeeded. It is one JSON file under ``DATA_DIR`` (atomic
   write, a missing or corrupt file reads as empty), so it survives a restart, and ``run_forever`` drains it on its own
   schedule after the game has started: growing waits (``LIST_BASE_S`` x ``LIST_FACTOR`` per attempt, capped at
   ``LIST_CAP_S``), at most ``LIST_MAX_ATTEMPTS`` tries, then the item is ``gave-up`` and stays an open fault until the real
   step succeeds some other way (``resolve``) or an operator clears it. A stage registers the function that redoes one item
   with ``register_handler``.

The record says which it was (``log_rings.record_soft_failure(..., outcome=...)``): retried-and-fixed, substitute-in-place-
retry-pending, or gave-up-at-cap. The last two are OPEN faults: ``open_faults()`` feeds the admin page, the health alarm and
``deploy/orwell-doctor.sh --status``, naming the item.

Vault-free by construction: the list holds a kind, an owner, an item id, a small payload the CALLER keeps to ids and counts, an
attempt count, times and a short machine reason. Never cast text, never a model reply.
"""

from __future__ import annotations

import asyncio
import atexit
import copy
import importlib
import json
import logging
import random
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from core.atomic_io import atomic_write_json
from src import log_rings
from src.constants import DATA_DIR

logger = logging.getLogger(__name__)

# -- the named knobs -----------------------------------------------------------------------------------------------------
IMMEDIATE_RETRIES = 1        # at once, with a corrective message naming the failure
BACKOFF_RETRIES = 2          # then this many more, after a growing wait
BACKOFF_BASE_S = 2.0         # first wait; each later wait is BACKOFF_FACTOR times the one before
BACKOFF_FACTOR = 3.0
BACKOFF_CAP_S = 20.0         # no single inline wait is longer than this
JITTER_FRACTION = 0.25       # each wait is spread by +/- this fraction so a burst of steps does not retry in lockstep
INLINE_BUDGET_S = 45.0       # the inline phase (waits plus the attempts) never runs past this: game start never waits longer

LIST_BASE_S = 60.0           # first wait before the worker redoes a listed item; grows by LIST_FACTOR per failed attempt
LIST_FACTOR = 3.0
LIST_CAP_S = 1800.0          # the longest wait between two worker attempts
LIST_MAX_ATTEMPTS = 8        # the named cap: after this many worker attempts the item is gave-up (still an open fault)
WORKER_POLL_S = 30.0         # how often the worker looks for due items
WORKER_BATCH = 3             # at most this many items per pass, so a long list never bursts the model or image provider
HANDLER_TIMEOUT_S = 300.0    # one handler call may not hold the worker longer than this
PAYLOAD_MAX_CHARS = 2000     # the cap on one item's payload once serialised

STATUS_PENDING = "pending"
STATUS_GAVE_UP = "gave-up"

RETRY_LIST_PATH = Path(DATA_DIR) / "orwell_retry_list.json"

# The modules whose stages register a handler. The worker imports them at start, so a restart finds the handlers again before it
# drains an item a previous process left behind.
HANDLER_MODULES: tuple = (
    "src.orwell_cast_gate",
    "src.orwell_cast_believability",
    "src.orwell_prewarm",  # ORW-1486: cast-warm, warm-stage, world-capture, pregame-buffer, next-season-warm, portrait-start
    "src.orwell_season_checklist",  # ORW-1486: season-step, season-resume
    "src.orwell_cast_identity",
    "src.orwell_cast_genesis",
    "src.orwell_photo_brief",
    "src.orwell_cast_authoring",  # ORW-1470: the authoring retry-list kinds (look-card, fit-audit)
)

_LOCK = threading.Lock()
_ACTIVE: set = set()          # (kind, owner, item) the worker is redoing in THIS process
_HANDLERS: dict = {}          # kind -> async fn(owner, item, payload)


class RetryFailure(Exception):
    """A handler raises this to fail with a machine reason (``RetryFailure("still-unauthored")``): the worker backs off and keeps the reason."""

    def __init__(self, reason: str = "failed"):
        super().__init__(reason)
        self.reason = reason


class Obsolete(Exception):
    """A handler raises this when the item no longer applies (the card is gone, the season moved on). The item is dropped."""


@dataclass
class RetryOutcome:
    ok: bool
    value: Any = None
    attempts: int = 0
    reason: Optional[str] = None      # the last failure, a short machine reason
    outcome: Optional[str] = None     # a log_rings.OUTCOME_*: set when the helper recorded one
    deferred: bool = False            # the item was put on the persisted retry list
    waited_s: float = 0.0
    reasons: list = field(default_factory=list)


def _reason(r: Any) -> str:
    return re.sub(r"[^a-z0-9:_.-]+", "-", str(r if r is not None else "unknown").lower()).strip("-")[:60] or "unknown"


def _exc_reason(e: BaseException) -> str:
    """A machine reason from an exception: its class name only (the message can carry model or player text)."""
    return _reason("raised:" + type(e).__name__)


def corrective_message(reason: str) -> str:
    """The note a retry carries so the model is told what was wrong: the failure by its machine name, never the earlier reply."""
    return ("Your previous answer was rejected (" + _reason(reason) + "). Answer again and fix exactly that; "
            "keep everything that was fine.")


def backoff_wait_s(n: int, rng: Optional[Callable[[], float]] = None) -> float:
    """The inline wait before backoff retry ``n`` (1-based): BACKOFF_BASE_S x BACKOFF_FACTOR^(n-1), capped, with jitter."""
    base = min(BACKOFF_CAP_S, BACKOFF_BASE_S * (BACKOFF_FACTOR ** max(0, int(n) - 1)))
    r = (rng or random.random)()
    return max(0.0, base * (1.0 + JITTER_FRACTION * (2.0 * r - 1.0)))


def list_wait_s(attempts: int, rng: Optional[Callable[[], float]] = None) -> float:
    """The wait before the worker's next attempt after ``attempts`` failed worker attempts (0 = the first)."""
    base = min(LIST_CAP_S, LIST_BASE_S * (LIST_FACTOR ** max(0, int(attempts))))
    r = (rng or random.random)()
    return max(0.0, base * (1.0 + JITTER_FRACTION * (2.0 * r - 1.0)))


@dataclass
class Defer:
    """Where an item goes when the inline phase did not get it right: the retry-list kind (a registered handler), the owner, the
    item id, the small id-only payload the handler needs, and the name of the substitute the stage has put in place."""
    kind: str
    owner: Optional[str]
    item: str
    payload: Optional[dict] = None
    substitute: str = "substitute-in-place"


def _record(step: str, reason: str, *, corrected: Optional[str], outcome: str, owner, item) -> None:
    try:
        log_rings.record_soft_failure(step, reason, corrected=corrected, outcome=outcome, user=owner, item=item)
    except Exception as e:  # failsoft-ok: the record must never break a step; the WARN inside the recorder already carried it
        logger.debug("[retry-policy] record failed: %s", e)


async def _default_sleep(seconds: float) -> None:
    """The inline wait between attempts. A module-level seam so the test suite (tests/conftest.py) can make a stub that raises cost no wall-clock time."""
    await asyncio.sleep(seconds)


def defer_now(step: str, why: str, *, kind: str, owner: Optional[str], item: str, payload: Optional[dict] = None,
              substitute: str = "substitute-in-place", reason: Optional[str] = None) -> bool:
    """A stage that already put its substitute in place: list the item for the worker and record ``substitute-in-place-retry-pending``
    (an OPEN fault until the real step succeeds). Returns True when the item is on the list. Never raises."""
    ok = enqueue(kind, owner, item, payload=payload, reason=reason or why)
    _record(step, why, corrected=substitute, outcome=log_rings.OUTCOME_PENDING, owner=owner, item=item)
    return ok


async def run_with_retry(call: Callable[[Optional[str]], Awaitable[Any]], *, step: str,
                         check: Optional[Callable[[Any], Optional[str]]] = None,
                         owner: Optional[str] = None, item: Optional[str] = None,
                         defer: Optional[Defer] = None,
                         immediate_retries: Optional[int] = None, backoff_retries: Optional[int] = None,
                         budget_s: Optional[float] = None, none_is_failure: bool = True,
                         give_up_if: Optional[Callable[[], bool]] = None,
                         sleep: Optional[Callable[[float], Awaitable[Any]]] = None,
                         clock: Optional[Callable[[], float]] = None,
                         rng: Optional[Callable[[], float]] = None) -> RetryOutcome:
    """Run ``call(note)`` until it is right, inside the inline budget.

    ``call`` gets ``None`` on the first attempt and a corrective message (naming the last failure) on every retry. An attempt FAILS
    when it raises (anything but cancellation), returns ``None``, or ``check(value)`` returns a reason string. The first attempt, then
    ``IMMEDIATE_RETRIES`` at once, then ``BACKOFF_RETRIES`` after growing jittered waits; a wait that would pass ``budget_s``
    (default ``INLINE_BUDGET_S``) ends the inline phase instead.

    The record: right after a failure => ``retried-and-fixed``. Still failing => with ``defer`` the item is put on the persisted retry
    list and the record says ``substitute-in-place-retry-pending`` (the caller then puts its substitute in place); without ``defer``
    nothing will try again, and the record is an "uncorrected" soft failure. A first-try success records nothing. Never raises (but a
    cancellation propagates). ``give_up_if()`` is asked before every retry: when it is true (a provider known to be out of credit, say) the
    inline phase ends at once instead of spending waits on a call that cannot succeed. ``none_is_failure=False`` treats a ``None`` return as an answer (only a raise or a failed check retries)."""
    n_imm = IMMEDIATE_RETRIES if immediate_retries is None else max(0, int(immediate_retries))
    n_back = BACKOFF_RETRIES if backoff_retries is None else max(0, int(backoff_retries))
    budget = INLINE_BUDGET_S if budget_s is None else float(budget_s)
    _sleep = sleep or _default_sleep
    _clock = clock or time.monotonic
    t0 = _clock()
    res = RetryOutcome(ok=False)
    note: Optional[str] = None
    total = 1 + n_imm + n_back
    for i in range(total):
        if i > 0 and give_up_if is not None and give_up_if():
            break
        if i > n_imm:  # a backoff retry: wait first, unless the wait would pass the budget
            wait = backoff_wait_s(i - n_imm, rng)
            if (_clock() - t0) + wait > budget:
                break
            await _sleep(wait)
            res.waited_s += wait
        elif i > 0 and (_clock() - t0) > budget:
            break
        res.attempts += 1
        try:
            value = await call(note)
            why = "no-answer" if (value is None and none_is_failure) else (check(value) if (check is not None and value is not None) else None)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # failsoft-ok: a failed attempt is retried below and recorded at the end; the reason is kept
            value, why = None, _exc_reason(e)
        if not why:
            res.ok, res.value, res.reason = True, value, (res.reasons[-1] if res.reasons else None)
            break
        why = _reason(why)
        res.reasons.append(why)
        res.reason = why
        note = corrective_message(why)
    if res.ok:
        if res.reasons:
            res.outcome = log_rings.OUTCOME_FIXED
            _record(step, "fixed after %d attempt(s); first failure: %s" % (res.attempts, res.reasons[0]),
                    corrected="retried-until-right", outcome=res.outcome, owner=owner, item=item)
        return res
    if defer is not None:
        res.deferred = defer_now(step, "still failing after %d attempt(s): %s; on the retry list" % (res.attempts, res.reason),
                                 kind=defer.kind, owner=defer.owner if defer.owner is not None else owner, item=defer.item or item or "?",
                                 payload=defer.payload, substitute=defer.substitute, reason=res.reason)
        res.outcome = log_rings.OUTCOME_PENDING
    else:
        # No retry list behind this step: the inline phase was all there is. It is recorded as what it is (nothing corrected it), never as
        # "auto-corrected": the caller decides what stands in and, if the step matters, passes a Defer next time.
        _record(step, "still failing after %d attempt(s): %s; nothing will try again" % (res.attempts, res.reason),
                corrected=None, outcome=None, owner=owner, item=item)
    return res


# -- the persisted retry list ---------------------------------------------------------------------------------------------

def _okey(owner: Optional[str]) -> str:
    return str(owner) if owner else "default"  # the same bucket as orwell_cast_authoring._safe_user


def _ikey(kind: str, owner: Optional[str], item: str) -> str:
    return "%s|%s|%s" % (_reason(kind), _okey(owner), str(item)[:80])


def _num(v, default=None):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else default


def _clean_item(raw) -> Optional[dict]:
    if not isinstance(raw, dict) or not isinstance(raw.get("kind"), str) or not isinstance(raw.get("item"), str):
        return None
    att = raw.get("attempts")
    payload = raw.get("payload")
    return {
        "kind": _reason(raw["kind"]),
        "owner": _okey(raw.get("owner")),
        "item": raw["item"][:80],
        "payload": payload if isinstance(payload, dict) else {},
        "status": raw.get("status") if raw.get("status") in (STATUS_PENDING, STATUS_GAVE_UP) else STATUS_PENDING,
        "attempts": att if isinstance(att, int) and not isinstance(att, bool) and att >= 0 else 0,
        "reason": _reason(raw["reason"]) if raw.get("reason") else None,
        "first_at": _num(raw.get("first_at"), 0.0),
        "last_at": _num(raw.get("last_at"), 0.0),
        "next_at": _num(raw.get("next_at")),
    }


# ORW-1508: the list is written with atomic_write_json (a tmp file, an fsync, a rename). Called from the event loop (defer_now from a cast
# stage, the worker's own attempts) that fsync held every socket: 4.3 s on a loaded box (test_orw1461: _note_generation_failure ->
# defer_now -> enqueue -> _save). Every change is still made in memory under _LOCK, in order; a save made ON the loop thread hands a
# numbered snapshot to one writer thread, which writes only the newest snapshot and never an older one over a newer. Until it lands,
# _load() reads that snapshot, so a read after a write always sees it. A save made off the loop (a thread, a script, a test) writes
# at once, as before. Anything still pending at exit is written by the atexit flush.
# Lock order, everywhere: _LOCK -> _WRITE_LOCK -> _PEND_LOCK (a holder of a later lock never waits for an earlier one).
_WRITE_LOCK = threading.Lock()   # one file write at a time (the writer thread or an off-loop save)
_PEND_LOCK = threading.Lock()    # guards _PENDING and _SEQ
_PENDING: dict = {}               # str(path) -> (seq, snapshot) not yet on disk
_SEQ = {"next": 0, "written": {}}  # the last seq handed out; str(path) -> the last seq written
_WRITER = {"thread": None, "wake": threading.Event()}


def _on_loop_thread() -> bool:
    try:
        asyncio.get_running_loop()
        return True
    except RuntimeError:
        return False


def _write(path: str, seq: int, items: dict) -> None:
    """Write `items` as the list at `path` unless a newer snapshot already landed. Called with _WRITE_LOCK held."""
    with _PEND_LOCK:
        if seq <= _SEQ["written"].get(path, -1):
            return
    atomic_write_json(path, {"v": 1, "items": items})
    with _PEND_LOCK:
        _SEQ["written"][path] = max(seq, _SEQ["written"].get(path, -1))


def _writer_loop() -> None:
    while True:
        _WRITER["wake"].wait()
        _WRITER["wake"].clear()
        _drain_pending()


def _drain_pending() -> None:
    """Write every pending snapshot (the newest per path). A failed write stays pending for the next wake or the exit flush."""
    with _WRITE_LOCK:
        with _PEND_LOCK:
            batch = list(_PENDING.items())
        for path, (seq, items) in batch:
            try:
                _write(path, seq, items)
            except Exception as e:  # failsoft-ok: the snapshot stays pending; the next save or the exit flush writes it
                logger.warning("[retry-policy] could not write the retry list: %s", type(e).__name__)
                continue
            with _PEND_LOCK:
                if _PENDING.get(path, (None,))[0] == seq:
                    _PENDING.pop(path, None)


def flush() -> None:
    """Write any pending snapshot now (exit, tests). Never raises."""
    try:
        _drain_pending()
    except Exception:  # failsoft-ok: bookkeeping
        pass


def _discard_pending() -> None:
    """Drop every unwritten snapshot and wait out a write in flight (tests reset the list between tests)."""
    with _WRITE_LOCK:
        with _PEND_LOCK:
            for path, (seq, _items) in _PENDING.items():
                _SEQ["written"][path] = max(seq, _SEQ["written"].get(path, -1))
            _PENDING.clear()


atexit.register(flush)


def _load() -> dict:
    """{key: item}; a missing, corrupt or malformed file reads as empty, a malformed item is dropped. A snapshot not yet written wins."""
    with _PEND_LOCK:
        pending = _PENDING.get(str(RETRY_LIST_PATH))
    if pending is not None:
        return copy.deepcopy(pending[1])
    try:
        raw = json.loads(Path(RETRY_LIST_PATH).read_text(encoding="utf-8"))
    except Exception:  # failsoft-ok: a missing or corrupt list must never break a cast; it reads as empty
        return {}
    items = raw.get("items") if isinstance(raw, dict) else None
    if not isinstance(items, dict):
        return {}
    out = {}
    for k, v in items.items():
        c = _clean_item(v)
        if c is not None:
            out[str(k)] = c
    return out


def _save(items: dict) -> None:
    """Persist the list. Called with _LOCK held. On the event loop thread: hand the snapshot to the writer (ORW-1508); off it: write now."""
    path = str(RETRY_LIST_PATH)
    snap = copy.deepcopy(items)
    with _PEND_LOCK:
        _SEQ["next"] += 1
        seq = _SEQ["next"]
    if _on_loop_thread():
        with _PEND_LOCK:
            _PENDING[path] = (seq, snap)
        if _WRITER["thread"] is None or not _WRITER["thread"].is_alive():
            _WRITER["thread"] = threading.Thread(target=_writer_loop, name="retry-list-writer", daemon=True)
            _WRITER["thread"].start()
        _WRITER["wake"].set()
        return
    # Off the loop: write now, after any write in flight (it is older: its seq is lower, so _write keeps this one on disk).
    with _WRITE_LOCK:
        _write(path, seq, snap)
        with _PEND_LOCK:
            if _PENDING.get(path, (None,))[0] is not None and _PENDING[path][0] < seq:
                _PENDING.pop(path, None)


def enqueue(kind: str, owner: Optional[str], item: str, *, payload: Optional[dict] = None, reason: Optional[str] = None,
            delay_s: Optional[float] = None, now: Optional[float] = None) -> bool:
    """Put an item on the retry list (or refresh it: an item already listed keeps its attempts and first time). True when it is
    on the list afterwards. Never raises. ``payload`` must be ids and counts only (it is stored)."""
    try:
        t = time.time() if now is None else now
        pl = payload if isinstance(payload, dict) else {}
        if len(json.dumps(pl)) > PAYLOAD_MAX_CHARS:
            pl = {}
        with _LOCK:
            items = _load()
            k = _ikey(kind, owner, item)
            cur = items.get(k)
            wait = list_wait_s(0) if delay_s is None else max(0.0, float(delay_s))
            items[k] = {
                "kind": _reason(kind), "owner": _okey(owner), "item": str(item)[:80], "payload": pl or (cur or {}).get("payload") or {},
                "status": STATUS_PENDING, "attempts": (cur or {}).get("attempts", 0),
                "reason": _reason(reason) if reason else (cur or {}).get("reason"),
                "first_at": (cur or {}).get("first_at") or t, "last_at": t, "next_at": t + wait,
            }
            _save(items)
        return True
    except Exception as e:  # failsoft-ok: the list is recovery bookkeeping; the caller's own record already named the failure
        logger.warning("[retry-policy] could not list %s/%s: %s", kind, item, type(e).__name__)
        return False


def resolve(kind: str, owner: Optional[str], item: str) -> bool:
    """The real step succeeded by another route: close the item. True when something was closed. Never raises."""
    try:
        with _LOCK:
            items = _load()
            if items.pop(_ikey(kind, owner, item), None) is None:
                return False
            _save(items)
        return True
    except Exception as e:  # failsoft-ok: a failed close leaves the item listed; the worker will find it done and close it
        logger.warning("[retry-policy] could not close %s/%s: %s", kind, item, type(e).__name__)
        return False


def open_faults(now: Optional[float] = None) -> list:
    """Every item still open (pending or gave-up), oldest first, for the admin page, the health alarm and the doctor. Each is
    ``{kind, owner, item, status, outcome, attempts, reason, ageS, nextInS}``. Names the item; carries no cast text."""
    t = time.time() if now is None else now
    out = []
    try:
        with _LOCK:
            items = _load()
    except Exception:  # failsoft-ok: a failed read reports nothing open rather than breaking the status page
        return out
    for it in sorted(items.values(), key=lambda x: x.get("first_at") or 0.0):
        gave_up = it["status"] == STATUS_GAVE_UP
        out.append({
            "kind": it["kind"], "owner": it["owner"], "item": it["item"], "status": it["status"],
            "outcome": log_rings.OUTCOME_GAVE_UP if gave_up else log_rings.OUTCOME_PENDING,
            "attempts": it["attempts"], "reason": it["reason"],
            "ageS": max(0, int(t - (it["first_at"] or t))),
            "nextInS": None if gave_up or it["next_at"] is None else max(0, int(it["next_at"] - t)),
        })
    return out


def register_handler(kind: str, fn: Callable[[Optional[str], str, dict], Awaitable[Any]]) -> None:
    """Register the async function that redoes one item of ``kind``: ``fn(owner, item, payload)``. It returns normally when the real
    step is right now, raises to fail (the worker backs off), or raises ``Obsolete`` when the item no longer applies."""
    _HANDLERS[_reason(kind)] = fn


def _import_handler_modules() -> None:
    for m in HANDLER_MODULES:
        try:
            importlib.import_module(m)
        except Exception as e:  # failsoft-ok: one stage's import failure must not stop the worker for the others; it is logged
            logger.warning("[retry-policy] handler module %s did not import: %s", m, type(e).__name__)


async def _attempt(it: dict, now: float) -> str:
    """One worker attempt on one due item. Returns 'fixed' | 'dropped' | 'failed' | 'gave-up' | 'no-handler'."""
    k = _ikey(it["kind"], it["owner"], it["item"])
    fn = _HANDLERS.get(it["kind"])
    owner = None if it["owner"] == "default" else it["owner"]
    if fn is None:
        return "no-handler"
    why = None
    try:
        await asyncio.wait_for(fn(owner, it["item"], dict(it.get("payload") or {})), timeout=HANDLER_TIMEOUT_S)
        done = "fixed"
    except Obsolete:
        done = "dropped"
    except asyncio.CancelledError:
        raise
    except Exception as e:  # failsoft-ok: a failed attempt is counted, backed off and (at the cap) recorded just below
        done, why = "failed", _exc_reason(e) if not isinstance(e, asyncio.TimeoutError) else "timeout"
        if getattr(e, "reason", None):
            why = _reason(e.reason)
    with _LOCK:
        items = _load()
        cur = items.get(k)
        if cur is None:
            return done
        if done in ("fixed", "dropped"):
            items.pop(k, None)
            _save(items)
        else:
            cur["attempts"] += 1
            cur["last_at"], cur["reason"] = now, why
            if cur["attempts"] >= LIST_MAX_ATTEMPTS:
                cur["status"], cur["next_at"] = STATUS_GAVE_UP, None
                done = "gave-up"
            else:
                cur["next_at"] = now + list_wait_s(cur["attempts"])
            items[k] = cur
            _save(items)
    if done == "fixed":
        _record(it["kind"], "fixed by the retry list after %d earlier attempt(s)" % it["attempts"],
                corrected="retry-list", outcome=log_rings.OUTCOME_FIXED, owner=owner, item=it["item"])
    elif done == "gave-up":
        _record(it["kind"], "gave up after %d retry-list attempts: %s" % (LIST_MAX_ATTEMPTS, why),
                corrected="substitute-stands", outcome=log_rings.OUTCOME_GAVE_UP, owner=owner, item=it["item"])
    elif done == "dropped":
        logger.info("[retry-policy] %s/%s no longer applies; dropped", it["kind"], it["item"])
    return done


async def drain_once(now: Optional[float] = None) -> dict:
    """One worker pass: redo up to ``WORKER_BATCH`` due items, oldest first. Returns ``{item key: result}``. Never raises."""
    t = time.time() if now is None else now
    out: dict = {}
    try:
        with _LOCK:
            items = _load()
        due = sorted((i for i in items.values() if i["status"] == STATUS_PENDING and (i["next_at"] or 0.0) <= t),
                     key=lambda x: x.get("first_at") or 0.0)
    except Exception as e:  # failsoft-ok: a failed read ends this pass; the next one tries again
        logger.warning("[retry-policy] could not read the list: %s", type(e).__name__)
        return out
    for it in due[:WORKER_BATCH]:
        k = _ikey(it["kind"], it["owner"], it["item"])
        if k in _ACTIVE:
            continue
        _ACTIVE.add(k)
        try:
            out[k] = await _attempt(it, t)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # failsoft-ok: one item's failure never stops the others; the worker records it below
            out[k] = "error"
            _record("retry-policy:worker-error", _exc_reason(e), corrected="worker-continues",
                    outcome=log_rings.OUTCOME_PENDING, owner=None if it["owner"] == "default" else it["owner"], item=it["item"])
        finally:
            _ACTIVE.discard(k)
    return out


async def run_forever(poll_s: Optional[float] = None) -> None:
    """The worker loop (a startup task): import the stages' handlers, then drain the list every ``WORKER_POLL_S``. It keeps
    working after the game has started and picks up what a restart left on the list. Ends only on cancellation."""
    _import_handler_modules()
    while True:
        await drain_once()
        await asyncio.sleep(WORKER_POLL_S if poll_s is None else poll_s)


def start_worker() -> Optional["asyncio.Task"]:
    """Fire-and-forget ``run_forever`` from the startup event (the caller keeps the strong ref)."""
    try:
        return asyncio.get_running_loop().create_task(run_forever())
    except RuntimeError:
        return None


def running_count() -> int:
    """ORW-1475: retry-list attempts running in THIS process right now (an in-place update waits for none before it switches)."""
    return len(_ACTIVE)
