"""ORW-1313 (TC-5.3): a houseguest's promise is recorded from the SHOWN reply, never from a draft the one check replaced.

The narrator's own recordInteraction tool call runs on the DRAFT, before the one check. A casual assurance it carries from a houseguest ("you have my vote") used to be written at once,
and its houseguest was stood down from the voiced-promise back-fill. When the check then replaced the draft, the assurance stayed (a promise the player never saw) and a promise the
rewrite DID voice was never re-derived. A same-turn ceremony (advanceGame) could also read the row before the check finished.

With the one check on, such an assurance is HELD here instead of sent (`hold`). When the check gives its verdict (`settle`, from one_check_turn.check_turn):
- pass: the held assurance is written (`recordHeldAssurance`: the same row, the engine's own sincerity and earshot), unless a streaming screen cut text out of this very reply (see below);
- rewritten, plain line, pause, or the check failing: it is dropped (counted), and its houseguest is no longer stood down from the voiced-promise back-fill (`skip_by`), which reads
  the shown reply and records what that says.
A streaming screen that is not yet promoted into the check still cuts sentences from the reply the player sees, and the narrator's tool call was made on the text BEFORE that cut: the promise it
carried may have been voiced only in the sentence that was cut. The gate cannot tell which sentence held it (no phrase reading), so a turn the guards cut from writes nothing from the tool
call: the houseguest is freed for the back-fill, which reads the text actually shown and records only what that says.
With the check off nothing is held: byte-identical. The player's own assurances are never held (what the player typed does not change with the narration).
"""
from __future__ import annotations

import logging
import time
from typing import Any, Optional

logger = logging.getLogger(__name__)

HOLD_MAX_AGE_S = 300.0  # a hold no verdict claimed within this (a turn that ended before its check) is dropped, never applied to a later turn
_HELD: dict[str, list[dict]] = {}
_DROPPED: dict[str, set[str]] = {}
_COUNTS: dict[str, int] = {"held": 0, "applied": 0, "refused": 0, "dropped": 0, "stale": 0, "unsettled": 0, "cut": 0}


def _key(owner: Any) -> str:
    return str(owner or "default")


def _check_on() -> bool:
    """The loop's own switch (a game turn, `game_one_check` on and the hold on). Fail-closed: any trouble means nothing is held (today's behaviour)."""
    try:
        from src.agent_loop import one_check_active
        return bool(one_check_active("game"))
    except Exception:  # failsoft-ok: no switch read, nothing held
        return False


def _turn_was_cut(owner: Any) -> bool:
    """True when a guard cut characters out of this turn's reply (the cut ledger's own read-only count). Fail-open to False: no read, today's behaviour."""
    try:
        from src import guard_cuts
        return guard_cuts.turn_cut_chars(owner) > 0
    except Exception:  # failsoft-ok: no cut read, the held assurance is written as before
        return False


def counts() -> dict:
    return dict(_COUNTS)


def hold(owner: Any, assurance: Optional[dict], with_ids: Optional[list] = None) -> bool:
    """True when `assurance` (validated: {kind, from?}) is held for the check's verdict instead of being sent with the scene. Only a houseguest's (`from` set), only with the check on."""
    if not isinstance(assurance, dict) or not isinstance(assurance.get("from"), str) or not assurance["from"] or not _check_on():
        return False
    k = _key(owner)
    now = time.monotonic()
    fresh = [h for h in _HELD.get(k, []) if now - h["at"] <= HOLD_MAX_AGE_S]
    _COUNTS["stale"] += len(_HELD.get(k, [])) - len(fresh)
    fresh.append({"from": assurance["from"], "kind": assurance.get("kind"), "with": [str(i) for i in (with_ids or [])], "at": now})
    _HELD[k] = fresh
    _COUNTS["held"] += 1
    return True


async def settle(owner: Any, result: str) -> None:
    """The one check's verdict for this turn. `pass` writes what was held; anything else drops it and frees its houseguests for the back-fill. Never raises."""
    k = _key(owner)
    held = _HELD.pop(k, [])
    now = time.monotonic()
    live = [h for h in held if now - h["at"] <= HOLD_MAX_AGE_S]
    _COUNTS["stale"] += len(held) - len(live)
    if not live:
        return
    if result != "pass":
        _COUNTS["dropped"] += len(live)
        _DROPPED.setdefault(k, set()).update(h["from"] for h in live)
        logger.info(f"[orwell] shown-promise gate: dropped {len(live)} draft assurance(s), the check result was {result} user={owner}")
        return
    if _turn_was_cut(owner):
        _COUNTS["cut"] += len(live)
        _DROPPED.setdefault(k, set()).update(h["from"] for h in live)
        logger.info(f"[orwell] shown-promise gate: dropped {len(live)} draft assurance(s), a screen cut text from the shown reply user={owner}")
        return
    from src import orwell_engine as _oe
    for h in live:
        try:
            r = await _oe.record_held_assurance(h["from"], h["kind"], h["with"] or None, user=owner)
            ok = isinstance(r, dict) and r.get("accepted") is True
        except Exception as e:  # failsoft-ok: the assurance is enrichment; the shown reply stands (counted, logged)
            ok = False
            logger.debug(f"[orwell] shown-promise gate: write failed: {e}")
        _COUNTS["applied" if ok else "refused"] += 1


def skip_by(owner: Any, promise_by: set) -> set:
    """The houseguests the voiced-promise back-fill stands down for: `promise_by` minus any whose draft assurance this turn's check dropped. Clears the turn's record. A hold no verdict
    settled (the check did not run this turn) is dropped too, so the back-fill records what the shown reply says instead of nothing being recorded."""
    k = _key(owner)
    dropped = _DROPPED.pop(k, set())
    unsettled = _HELD.pop(k, [])
    if unsettled:
        _COUNTS["unsettled"] += len(unsettled)
        dropped |= {h["from"] for h in unsettled}
    return set(promise_by or ()) - dropped


def reset_for_tests() -> None:
    _HELD.clear()
    _DROPPED.clear()
    for c in _COUNTS:
        _COUNTS[c] = 0
