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
    """Forget this owner's snapshot facts, drift marks and world-block items (called at the start of EVERY turn, so a turn that does not settle never reads the previous turn's)."""
    _FACTS.pop(_okey(owner), None)
    _DRIFT_SEEN.pop(_okey(owner), None)
    _ITEMS.pop(_okey(owner), None)
    _BLOCK.pop(_okey(session_id), None)


# ---- slice S7 (ORW-1285 / TC-2.8): the world block goes to the narrator as the LAST message -------------------------------------------------------------------------------
_BLOCK: "dict[str, str]" = {}  # session key -> this turn's world block text (the engine's `worldBlock`), consumed once by the context builder
_ITEMS: "dict[str, dict]" = {}  # owner key -> this turn's must-voice items (`worldBlockItems`), for the presence check's excused names


def stash_block(session_id: Any, owner: Any, mp: Any) -> bool:
    """Keep this turn's world block from the moment-prompt answer. True when there is one (the turn then frames who is where from the block alone). A missing or blank block CLEARS any earlier one
    for this session and owner, so a stale block never rides onto a turn whose own prompt had none."""
    text = mp.get("worldBlock") if isinstance(mp, dict) else None
    items = mp.get("worldBlockItems") if isinstance(mp, dict) else None
    if isinstance(text, str) and text.strip():
        _bounded(_BLOCK)
        _BLOCK[_okey(session_id)] = text
        if isinstance(items, dict):
            _bounded(_ITEMS)
            _ITEMS[_okey(owner)] = items
        else:
            _ITEMS.pop(_okey(owner), None)
        return True
    _BLOCK.pop(_okey(session_id), None)
    _ITEMS.pop(_okey(owner), None)
    return False


def has_block(session_id: Any) -> bool:
    """Is a world block waiting for this session's context (stashed this turn, not yet consumed)?"""
    return _okey(session_id) in _BLOCK


def pop_block(session_id: Any) -> Optional[str]:
    """Consume this session's world block (one-shot, like the hard constraints), or None."""
    return _BLOCK.pop(_okey(session_id), None)


def must_voice_items(owner: Any) -> "list[dict]":
    """This turn's must-voice arrivals and departures as the block listed them: [{name, kind, groupId?, asleep?}] (production items have no name and are left out)."""
    items = _ITEMS.get(_okey(owner)) or {}
    return [dict(it) for it in ((items.get("mustVoice") or []) if isinstance(items, dict) else [])
            if isinstance(it, dict) and it.get("kind") in ("arrival", "departure") and isinstance(it.get("name"), str) and it["name"].strip()]


def sleep_items(owner: Any) -> "tuple[list, list]":
    """ORW-1273 (TC-0.14): (woke, fell asleep) in the player's room, as this turn's block listed them."""
    items = _ITEMS.get(_okey(owner)) or {}
    def names(key):
        v = items.get(key) if isinstance(items, dict) else None
        return [n.strip() for n in v if isinstance(n, str) and n.strip()] if isinstance(v, list) else []
    return names("wakes"), names("fellAsleep")


def hoh_room_items(owner: Any) -> "Optional[dict]":
    """ORW-1286 (R2-3): this turn's HOH-room item from the block, or None: {hoh: the new HOH's name, open: the room is open to the house now, mustVoice: the lines to voice ("open", "letter")}."""
    items = _ITEMS.get(_okey(owner)) or {}
    hr = items.get("hohRoom") if isinstance(items, dict) else None
    if not isinstance(hr, dict) or not isinstance(hr.get("hoh"), str) or not hr["hoh"].strip():
        return None
    mv = [t for t in (hr.get("mustVoice") or []) if t in ("open", "letter")] if isinstance(hr.get("mustVoice"), list) else []
    return {"hoh": hr["hoh"].strip(), "open": hr.get("open") is True, "mustVoice": mv}


def heard_words_item(owner: Any) -> "Optional[dict]":
    """ORW-1664: this turn's phrase echo from the block, or None: {name: the holder, words: the player's own words they were picked to use back, once}."""
    items = _ITEMS.get(_okey(owner)) or {}
    hw = items.get("heardWords") if isinstance(items, dict) else None
    if not isinstance(hw, dict) or not isinstance(hw.get("name"), str) or not hw["name"].strip() or not isinstance(hw.get("words"), str) or not hw["words"].strip():
        return None
    return {"name": hw["name"].strip(), "words": hw["words"].strip()}


def must_voice_names(owner: Any) -> "tuple[set, set]":
    """(arriving, leaving): the names the block told the narrator to voice this turn. An arrival may be written present; a departure is excused only in a sentence that shows the exit."""
    items = _ITEMS.get(_okey(owner)) or {}
    arrived, left = set(), set()
    for it in (items.get("mustVoice") or []) if isinstance(items, dict) else []:
        if isinstance(it, dict) and isinstance(it.get("name"), str) and it["name"].strip():
            (arrived if it.get("kind") == "arrival" else left if it.get("kind") == "departure" else set()).add(it["name"].strip())
    return arrived, left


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


#: ORW-1282: the engine's move reason categories (``MOVE_CATEGORIES`` in the engine); anything else is not counted.
_MOVE_CATEGORIES = ("routine-personality", "scheme", "scarcity", "show-pacing", "summoned", "narrator")


def _note_move_day(user: Any, day: Any) -> None:
    """ORW-1282 (TC-2.5): the finished game day's move counts go to the turn row for the season accuracy report, and nowhere else (the narrator never sees them). Fail-soft."""
    try:
        if not isinstance(day, dict) or not isinstance(day.get("day"), int) or not isinstance(day.get("byCategory"), dict):
            return
        from src import orwell_sync_ledger as _led
        counts = {c: day["byCategory"].get(c) for c in _MOVE_CATEGORIES}
        counts["held"] = day.get("held")
        for name, n in counts.items():
            if isinstance(n, int) and not isinstance(n, bool) and n > 0:
                _led.note_counter(user, "move-day:%d:%s" % (day["day"], name), n)
    except Exception as e:  # failsoft-ok: telemetry must never hurt the turn
        logger.warning("[world-first] move-day note failed: %s", type(e).__name__)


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
    except Exception as e1:  # failsoft-ok: see below
        # ORW-1443 (S2): a timeout does not mean the engine did not settle: it may have frozen the picture and answered too late, and would then stay frozen with this turn running on no id. settleWorld is idempotent per
        # message id (a repeat returns the stored view), so ask once more: the same id comes back when the first call landed, and the world settles now when it did not.
        logger.warning("[world-first] settleWorld failed once (%s); asking again for the same message", type(e1).__name__)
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
    _note_move_day(user, res.get("moveDay"))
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
