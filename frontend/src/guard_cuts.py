"""ORW-1208 - the reply-guard cut ledger: no guard removes or rewrites reply text silently.

Every guard that deletes, strips, cuts or rewrites narration text reports it here with its NAME, the REMOVED text length and a REASON
(`record`). One log line per cut: `[orwell] guard-cut guard=<name> action=<drop|rewrite|cut-scene> chars=<n> reason=<why> phrase=<what matched>`.
The phrase is the short matched span (never the whole removed text, never the player's message).

The streaming caller also accounts each guard STAGE (`stage`): it compares the chunk before and after that stage, and a stage that removed text
with no `record` from inside it logs an `unattributed` cut line, so a guard that forgot to report is still visible. At the end of a turn `flush`
writes ONE audit line: `[orwell] guard-cut-audit user=<u> cuts=<n> chars=<n> guards=<name:count/chars,...> unattributed=<n>`, and returns the
totals. Process totals (`totals()`) feed the ops view.

Pure bookkeeping, process-local, never raises, never changes text.
"""
from __future__ import annotations

import collections
import logging
import threading
from typing import Any, Dict, Optional

logger = logging.getLogger("src.agent_loop")  # the guard lines sit next to the other [orwell] guard lines in fe.log

_LOCK = threading.Lock()
_TURN: Dict[Any, Dict[str, Any]] = {}
_TOTALS: "collections.Counter[str]" = collections.Counter()
_TOTAL_CHARS: "collections.Counter[str]" = collections.Counter()
_PHRASE_MAX = 60


def _key(owner) -> str:
    return str(owner) if owner is not None else "-"


def _turn(owner) -> Dict[str, Any]:
    k = _key(owner)
    st = _TURN.get(k)
    if st is None:
        st = _TURN[k] = {"n": 0, "chars": 0, "by": collections.OrderedDict(), "unattributed": 0, "seq": 0}
    return st


def record(owner, guard: str, removed: Any = "", reason: str = "", *, phrase: str = "", action: str = "drop", chars: Optional[int] = None) -> None:
    """Report one cut. `removed` is the removed text (only its length is logged); `chars` overrides the length (a rest-of-scene cut whose length
    is not known yet). `action`: drop (a sentence or unit removed), rewrite (a phrase replaced in place), cut-scene (the rest of the scene)."""
    try:
        n = int(chars) if chars is not None else len(removed or "")
        ph = " ".join(str(phrase or "").split())[:_PHRASE_MAX]
        with _LOCK:
            st = _turn(owner)
            st["n"] += 1
            st["seq"] += 1
            st["chars"] += n if action != "rewrite" else 0
            cnt, ch = st["by"].get(guard, (0, 0))
            st["by"][guard] = (cnt + 1, ch + (n if action != "rewrite" else 0))
            _TOTALS[guard] += 1
            _TOTAL_CHARS[guard] += n
        logger.warning("[orwell] guard-cut guard=%s action=%s chars=%d reason=%s phrase=%r user=%s", guard, action, n, reason or "-", ph, owner)
    except Exception:  # failsoft-ok: bookkeeping only
        pass


def mark(owner) -> int:
    """A marker taken before a guard stage runs: `stage` uses it to tell whether the stage reported its own cuts."""
    try:
        with _LOCK:
            return _turn(owner)["seq"]
    except Exception:  # failsoft-ok: bookkeeping only
        return 0


def stage(owner, name: str, before: Any, after: Any, marker: int) -> None:
    """Account one guard stage of the stream: when it removed text and did not `record` the cut itself, log it as unattributed (so it is never silent)."""
    try:
        b, a = before or "", after or ""
        if b == a:
            return
        lost = len(b) - len(a)
        with _LOCK:
            st = _turn(owner)
            reported = st["seq"] > marker
            if not reported:
                st["unattributed"] += 1
        if not reported and lost > 0:
            record(owner, name, chars=lost, reason="stage removed text without reporting the guard", phrase="", action="drop")
    except Exception:  # failsoft-ok: bookkeeping only
        pass


def turn_cut_chars(owner) -> int:
    """Characters guards removed from this owner's current turn so far (0 when none). Post-turn checks read it to tell a guard's cut from the model's omission."""
    try:
        with _LOCK:
            st = _TURN.get(_key(owner))
            return int(st["chars"]) if st else 0
    except Exception:  # failsoft-ok: bookkeeping only
        return 0


def flush(owner) -> Dict[str, Any]:
    """End of turn: write the one audit line (only when something was cut) and reset. Returns {cuts, chars, guards, unattributed}."""
    try:
        with _LOCK:
            st = _TURN.pop(_key(owner), None)
        if not st or not st["n"]:
            return {"cuts": 0, "chars": 0, "guards": {}, "unattributed": 0}
        guards = {g: {"count": c, "chars": ch} for g, (c, ch) in st["by"].items()}
        logger.warning("[orwell] guard-cut-audit user=%s cuts=%d chars=%d guards=%s unattributed=%d", owner, st["n"], st["chars"],
                       ",".join(f"{g}:{c}/{ch}" for g, (c, ch) in st["by"].items()), st["unattributed"])
        return {"cuts": st["n"], "chars": st["chars"], "guards": guards, "unattributed": st["unattributed"]}
    except Exception:  # failsoft-ok: bookkeeping only
        return {"cuts": 0, "chars": 0, "guards": {}, "unattributed": 0}


def totals() -> Dict[str, Dict[str, int]]:
    """Process totals per guard since start: {guard: {cuts, chars}}."""
    with _LOCK:
        return {g: {"cuts": _TOTALS[g], "chars": _TOTAL_CHARS[g]} for g in _TOTALS}


def reset() -> None:
    """Tests only."""
    with _LOCK:
        _TURN.clear()
        _TOTALS.clear()
        _TOTAL_CHARS.clear()
