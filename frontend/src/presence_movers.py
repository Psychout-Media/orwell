"""ORW-1288 (TC-2.11): one counted front-end log line per houseguest move the web tier commits, so a played run can read how often anything other than the engine's own rules moved
somebody. The movers left after #4355 (the narration-driven ones are gone): the plan commit's moves (the player's own words name the houseguest and the room), the pre-reply companion
re-seat, and the operator's regroup. A line is written only for a move the engine committed (`status` "moved"), never for a planned or refused one.

    [presence-mover] mover=<kind> n=<running count of that kind in this process>

Counts only: no houseguest, room or user is written. `scripts/live-run/presence_read.py` reads these lines out of a run's fe.log."""
from __future__ import annotations

import logging
import threading

logger = logging.getLogger(__name__)

MOVERS = ("plan-move", "companion-seat", "ops-regroup")
_LOCK = threading.Lock()
_COUNTS: dict = {}


def note(mover: str) -> int:
    """One committed move by `mover` (one of MOVERS): count it and write the line. Returns the running count. Never raises."""
    try:
        if mover not in MOVERS:
            raise ValueError(mover)
        with _LOCK:
            n = _COUNTS.get(mover, 0) + 1
            _COUNTS[mover] = n
        logger.info("[presence-mover] mover=%s n=%d", mover, n)
        return n
    except Exception as e:  # failsoft-ok: telemetry-only (a counting slip never touches the move)
        logger.warning("[presence-mover] count failed: %s", type(e).__name__)
        return 0


def counts() -> dict:
    with _LOCK:
        return dict(_COUNTS)


def reset() -> None:
    with _LOCK:
        _COUNTS.clear()
