"""World first, slice S2 (ORW-1247 / TC-2.1): the front end's half of the turn order.

With ``ORWELL_WORLD_FIRST`` on, a game turn settles the world once, after every engine write that comes before the narrator and immediately before the briefing is built. The engine freezes what the
player can perceive and returns a ``snapshotId``. That id is kept here (per session for the prompt call, per owner for the reply check) so the prompt, the reply check and the faithfulness judge all read the
SAME frozen facts. Nothing here runs with the setting off. Everything is fail-open: a settle that fails or times out leaves the turn exactly as it is without the setting (no id, the live board is read).

Public facts only (ids and names of houseguests in the player's room); never a hidden engine fact."""
from __future__ import annotations

import logging
import time
from typing import Any, Optional

logger = logging.getLogger(__name__)

_FACTS: "dict[str, dict]" = {}  # owner key -> the frozen facts (turnFacts, which carry the snapshotId) of that owner's turn in flight, read once per turn; the prompt call gets the id as an argument
_DRIFT_SEEN: "dict[str, set]" = {}  # owner key -> the drift kinds already counted this turn (one count per kind per turn, not per chunk)
_MAX = 256
SETTLE_STATS: "dict[str, Any]" = {"settled": 0, "failed": 0, "snapshotMissing": 0, "drift": {}, "ms": []}  # `ms`: the last 200 settle latencies, for the p50/p90 measure (budget: p90 under 300 ms)


def _okey(owner: Any) -> str:
    return "" if owner is None else str(owner)


def _bounded(d: dict) -> None:
    while len(d) > _MAX:  # evict the oldest entry, never everything
        d.pop(next(iter(d)))


def clear(session_id: Any, owner: Any) -> None:
    """Forget this owner's snapshot facts and drift marks (called at the start of EVERY turn, so a turn that does not settle never reads the previous turn's). `session_id` is unused, kept for callers."""
    _FACTS.pop(_okey(owner), None)
    _DRIFT_SEEN.pop(_okey(owner), None)


def present_from_facts(present: Any, asleep_ids: Any, facts: Any) -> Any:
    """The turn-start company of the player's room, from the snapshot: a houseguest on the live `present` list who the snapshot lists as awake in the room (`here`) or asleep (`asleep`), the sleepers keeping an
    `asleep: True` mark (the engine's `here` is awake-only, while the board's `present` lists both). `asleep_ids` is the live board's sleepers (to tell sleepers from awake when comparing). A NEW list;
    `present` as it is when it or the facts are unreadable."""
    try:
        if not isinstance(present, list) or not isinstance(facts, dict) or not isinstance(facts.get("here"), list):
            return present
        keep = {str(i) for i in facts["here"]}
        sleepers = {str(i) for i in (facts.get("asleep") or [])} | {str(i) for i in (asleep_ids or [])}
        out = []
        for p in present:
            if not isinstance(p, dict):
                continue
            pid = str(p.get("id"))
            if pid in keep or pid in sleepers:
                out.append({**p, "asleep": True} if pid in sleepers else p)
        return out
    except Exception:  # failsoft-ok: unreadable facts leave the list alone
        return present


def facts_for_owner(owner: Any) -> Optional[dict]:
    """The frozen facts of the turn in flight for `owner`, or None (no settle this turn, or the engine no longer held the snapshot). Synchronous: read from what `settle_for_turn` fetched."""
    return _FACTS.get(_okey(owner))


def note_drift(kind: str, owner: Any = None) -> None:
    """The live board differed from the turn's snapshot when the check read it (a narrator tool moved someone after the freeze, or the engine moved them anyway): counted once per kind per turn, never a conflict."""
    seen = _DRIFT_SEEN.setdefault(_okey(owner), set())
    if kind in seen:
        return
    seen.add(kind)
    _bounded(_DRIFT_SEEN)
    SETTLE_STATS["drift"][kind] = SETTLE_STATS["drift"].get(kind, 0) + 1
    logger.info("[world-first] drift kind=%s", kind)


def _percentile(xs: "list[float]", q: float) -> float:
    s = sorted(xs)
    return s[min(len(s) - 1, int(q * len(s)))] if s else 0.0


def stats() -> "dict[str, Any]":
    """Counts and the settle latency percentiles, for the admin health snapshot. No text, no names."""
    ms = list(SETTLE_STATS["ms"])
    return {"settled": SETTLE_STATS["settled"], "failed": SETTLE_STATS["failed"], "snapshotMissing": SETTLE_STATS["snapshotMissing"], "drift": dict(SETTLE_STATS["drift"]),
            "settleMsP50": round(_percentile(ms, 0.5), 1), "settleMsP90": round(_percentile(ms, 0.9), 1)}


async def settle_for_turn(user: Any, session_id: Any, message_id: Any) -> Optional[str]:
    """Call `settleWorld` for this message and keep the snapshot id. Returns the id, or None when there is none (the call failed, or the engine answered without one): the turn then carries on exactly as
    it would without the setting. Also reads the frozen facts once (`turnFacts`) so the reply check can use them without another engine read; a missing snapshot is logged, never raised."""
    clear(session_id, user)
    if not message_id:
        return None
    from src import orwell_engine
    t0 = time.monotonic()
    try:
        res = await orwell_engine.settle_world(str(message_id), user=user)
    except Exception as e:  # failsoft-ok: a failed settle must never stop the turn; the board is read live as without the setting
        SETTLE_STATS["failed"] += 1
        logger.warning("[world-first] settleWorld failed (turn carries on without a snapshot): %s", type(e).__name__)
        return None
    ms = (time.monotonic() - t0) * 1000.0
    sid = res.get("snapshotId") if isinstance(res, dict) else None
    SETTLE_STATS["ms"] = (SETTLE_STATS["ms"] + [ms])[-200:]
    if not isinstance(sid, str) or not sid:
        reason = res.get("reason") if isinstance(res, dict) else None  # "no-game" / "not-opted-in": nothing was frozen, the turn carries on as a failed settle would
        SETTLE_STATS["failed"] += 1
        logger.warning("[world-first] settleWorld froze nothing (reason=%s)", reason if reason in ("no-game", "not-opted-in") else "none")
        return None
    SETTLE_STATS["settled"] += 1
    minutes = res.get("minutes") if isinstance(res, dict) else None
    deferred = res.get("deferredApplied") if isinstance(res, dict) else None
    logger.info("[world-first] settled ms=%.0f minutes=%s deferredApplied=%s", ms, minutes, deferred)  # ids and numbers only
    try:
        facts = await orwell_engine.turn_facts(sid, user=user)
    except Exception as e:  # failsoft-ok: the check falls back to a live read
        facts = None
        logger.warning("[world-first] turnFacts failed: %s", type(e).__name__)
    if isinstance(facts, dict) and facts.get("snapshotId") == sid:
        _bounded(_FACTS)
        _FACTS[_okey(user)] = facts
    else:
        SETTLE_STATS["snapshotMissing"] += 1
        logger.info("[world-first] snapshot-missing: the check reads the live board")
    return sid
