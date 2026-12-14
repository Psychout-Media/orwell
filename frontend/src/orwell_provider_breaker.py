"""ORW-1601 - a provider-wide failure is not a houseguest's failure.

Before: a burst of HTTP 402 (out of credit) answers spent every houseguest's per-season authoring budget
(``orwell_cast_authoring._attempt_ledger``) in under a minute, so once the balance was back every card stayed on the
deterministic floor until a restart. A 402 or 401 says nothing about the houseguest being authored; it says the account
cannot be used.

Now, per owner:
  * a provider-wide answer (HTTP 401/402, or an error naming an empty balance) TRIPS this breaker; the authoring call that
    met it is not charged to the houseguest, and the houseguest is parked for re-authoring;
  * while the breaker is open, authoring makes no call (it answers ``ProviderPaused`` locally); ONE probe call is let
    through after each wait, and the waits grow (``BASE_WAIT_S`` doubling up to ``CAP_WAIT_S``);
  * a probe that answers closes the breaker, and the parked houseguests are re-authored (``orwell_cast_authoring``'s
    recovery loop), with no restart and no new season.

The first trip records ONE admin-visible soft failure ``cast-authoring:provider-paused`` (and, for a 401, a provider alert:
the 402 page already comes from ``orwell_provider_credit``); the close records it fixed.

Vault-free: owner keys, status codes, counts and times only.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Any, Optional

logger = logging.getLogger(__name__)

BASE_WAIT_S = 15.0
FACTOR = 2.0
CAP_WAIT_S = 600.0
PROVIDER_WIDE_STATUSES = frozenset({401, 402})
_BALANCE_MARKERS = ("insufficient_balance", "insufficient balance", "out of credit")

_LOCK = threading.Lock()
_STATE: dict[str, dict] = {}


def _now() -> float:
    """The breaker's clock (a seam: the tests drive a fake one together with ``sleep``)."""
    return time.monotonic()


async def sleep(seconds: float) -> None:
    """The recovery loop's wait (a seam, like ``_now``)."""
    await asyncio.sleep(seconds)


class ProviderPaused(RuntimeError):
    """Raised in place of an authoring call while the provider is known to refuse every call. Never charged to a houseguest."""

    def __init__(self, status: Optional[int] = None):
        super().__init__("provider-paused")
        self.status = status


def provider_wide_status(exc: BaseException) -> Optional[int]:
    """The status when ``exc`` is a provider-wide refusal (the account, not the request), else None."""
    if isinstance(exc, ProviderPaused):
        return exc.status or 402
    for attr in ("status", "status_code"):
        try:
            st = int(getattr(exc, attr, None))
        except (TypeError, ValueError):
            continue
        if st in PROVIDER_WIDE_STATUSES:
            return st
    text = (str(getattr(exc, "detail", "") or "") + " " + str(exc)).lower()
    if any(m in text for m in _BALANCE_MARKERS):
        return 402
    return None


def wait_s(trips: int) -> float:
    """The wait before the next probe after ``trips`` failed answers in a row (1 = the first)."""
    return min(CAP_WAIT_S, BASE_WAIT_S * (FACTOR ** min(60, max(0, int(trips) - 1))))  # the exponent is clamped first: a week-long outage must not overflow the power before the cap applies


def _key(owner: Any) -> str:
    return str(owner) if owner else "default"


def allow(owner: Any) -> bool:
    """True when a call may go out: the breaker is closed, or it is open and its probe is due (this caller is the probe)."""
    k, t = _key(owner), _now()
    with _LOCK:
        rec = _STATE.get(k)
        if rec is None:
            return True
        if rec["probing"] or t < rec["probe_at"]:
            return False
        rec["probing"] = True
        return True


def trip(owner: Any, status: Optional[int]) -> None:
    """Record a provider-wide refusal. The first opens the breaker (one admin record); a failed probe makes the next wait longer."""
    k, t = _key(owner), _now()
    first = False
    with _LOCK:
        rec = _STATE.get(k)
        if rec is None:
            first = True
            rec = {"owner": k, "status": status, "trips": 1, "count": 0, "since": time.time(), "probing": False,
                   "probe_at": t + wait_s(1)}
            _STATE[k] = rec
        elif rec["probing"]:  # the probe failed: the next wait is longer
            rec["trips"] += 1
            rec["probing"] = False
            rec["probe_at"] = t + wait_s(rec["trips"])
        # else: a call already in flight when the breaker opened; the wait stands
        rec["count"] += 1
        rec["status"] = status or rec["status"]
    if first:
        _record_open(k, status)


def release(owner: Any) -> None:
    """The probe ended without telling (another failure, a cancellation): the breaker stays open and the next probe waits again."""
    k, t = _key(owner), _now()
    with _LOCK:
        rec = _STATE.get(k)
        if rec is not None and rec["probing"]:
            rec["probing"] = False
            rec["probe_at"] = t + wait_s(rec["trips"])


def ok(owner: Any) -> None:
    """A call answered: the provider is usable again. Closes the breaker (one admin record when it was open)."""
    k = _key(owner)
    with _LOCK:
        rec = _STATE.pop(k, None)
    if rec is not None:
        _record_closed(k, rec)


def is_open(owner: Any) -> bool:
    with _LOCK:
        return _key(owner) in _STATE


def until_probe(owner: Any) -> float:
    """Seconds until the next probe may go out (0 when the breaker is closed or the probe is due)."""
    t = _now()
    with _LOCK:
        rec = _STATE.get(_key(owner))
        if rec is None:
            return 0.0
        return max(0.0, rec["probe_at"] - t)


def snapshot() -> list:
    """Per open breaker: ``{owner, status, trips, count, sinceEpoch, nextProbeInS}`` (admin status)."""
    t = _now()
    with _LOCK:
        return [{"owner": r["owner"], "status": r["status"], "trips": r["trips"], "count": r["count"],
                 "sinceEpoch": int(r["since"]), "nextProbeInS": max(0, int(r["probe_at"] - t))} for r in _STATE.values()]


def reset() -> None:
    with _LOCK:
        _STATE.clear()


def _record_open(owner: str, status: Optional[int]) -> None:
    what = f"HTTP {status}" if status else "a provider-wide refusal"
    logger.warning(f"[provider-breaker] authoring provider answered {what} for {owner}: authoring paused, no houseguest is charged; "
                   f"one probe after {int(BASE_WAIT_S)}s, the waits grow")
    try:
        from src import log_rings
        log_rings.record_soft_failure(
            "cast-authoring:provider-paused",
            f"the authoring provider answered {what} (the account, not the request). Authoring is paused and probes again "
            f"after growing waits; the houseguests it could not author are re-authored when it answers.",
            corrected="provider-breaker", outcome=log_rings.OUTCOME_PENDING, user=None if owner == "default" else owner)
    except Exception:  # pragma: no cover - failsoft-ok: recorder-self
        pass
    if status == 401:  # a 402 is paged by orwell_provider_credit (ORW-1019); a refused key has no other page
        try:
            from src import orwell_alert_push
            orwell_alert_push.alert("authoring", "auth-refused",
                                    "The authoring provider refused the API key (HTTP 401). Cast authoring is paused; fix the key.")
        except Exception:  # pragma: no cover - failsoft-ok: the push is best effort
            pass


def _record_closed(owner: str, rec: dict) -> None:
    logger.info(f"[provider-breaker] authoring provider answers again for {owner} after {rec['count']} refusal(s); re-authoring the parked houseguests")
    try:
        from src import log_rings
        log_rings.record_soft_failure(
            "cast-authoring:provider-paused",
            f"the authoring provider answers again after {rec['count']} refusal(s); the parked houseguests are re-authored",
            corrected="provider-breaker", outcome=log_rings.OUTCOME_FIXED, user=None if owner == "default" else owner)
    except Exception:  # pragma: no cover - failsoft-ok: recorder-self
        pass
