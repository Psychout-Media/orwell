"""ORW-1208: every reply-guard cut is recorded and counted, so the cut rate is auditable.

A guard that deletes narration (a sentence, a speaker paragraph, the rest of a scene) calls ``record_cut``. The line carries the guard id, a short
hash of the removed text and the characters removed, never the text itself (narration is player and cast content). Each cut is also a RED-eligible
soft-failure event (``log_rings.record_soft_failure``) and is counted per guard in ``snapshot()``.

``record_cut`` also remembers, per owner, that a cut sentence carried a question to the player; the agent loop uses ``take_question_cut`` to ask the
model for one corrected re-voice instead of leaving the reply without its closing question. Fail-open: nothing here can hurt a turn.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from typing import Dict, Optional

logger = logging.getLogger(__name__)
_lock = threading.Lock()
_counts: Dict[str, int] = {}
_chars: Dict[str, int] = {}
_question_cut: Dict[str, float] = {}
_turn_cuts: Dict[str, list] = {}   # owner -> the cut texts of the running turn (memory only, never logged), for the post-turn "was it voiced" checks
_last_guard: Dict[str, str] = {}   # sentence hash -> guard id of the latest cut (bounded), so the speaker-turn seam knows WHY a head was cut
_turn_chars: Dict[str, int] = {}
_MAX_TURN_CUTS = 40
_MAX_HASHES = 400
_MAX_GUARDS = 200
_QUESTION_TTL_S = 180.0


def sentence_hash(text: str) -> str:
    """Short stable hash of the whitespace-normalised text (12 hex chars)."""
    return hashlib.sha256(" ".join(str(text or "").split()).encode("utf-8", "replace")).hexdigest()[:12]


def _key(owner) -> str:
    return str(owner) if owner is not None else "default"


# ORW-1259 (R5-2): THE cut ledger. Every place that removes, withholds or replaces reply text calls `record_cut` (directly or through `agent_loop._note_cut` / `chat_helpers._record_guard_cut`,
# which both end here). One call = one journal line with the stable prefix LEDGER_PREFIX (rule, characters, round, turn id, rewrite flag; never text) and one count per rule in the owner's
# pending ledger, which `orwell_sync_ledger.record_turn` drains into the turn row (`cutLedger`) for the season accuracy report. `reset_turn_context` / `set_turn_context` give the cut its round
# and turn id without every call site carrying them.
LEDGER_PREFIX = "[orwell] cut-ledger"
_turn_ctx: Dict[str, dict] = {}                      # owner -> {"turn": id, "round": n}
_ledger_pending: Dict[str, Dict[str, list]] = {}      # owner -> rule -> [cuts, chars], drained into the turn row
_ledger_total: Dict[str, Dict[str, list]] = {}        # owner -> rule -> [cuts, chars], since start (bounded by rule names)
_MISMATCH_RULE = "round-text-mismatch"


def set_turn_context(owner, turn_id=None, round_no=None) -> None:
    """Remember the running turn's id and round for the owner's next ledger lines. Never raises."""
    try:
        with _lock:
            c = _turn_ctx.setdefault(_key(owner), {})
            if turn_id is not None:
                c["turn"] = str(turn_id)[:64]
            if round_no is not None:
                c["round"] = int(round_no)
    except Exception:  # failsoft-ok: a context note never breaks the reply
        pass


def _ledger_write(rule: str, chars: int, owner, round_no, turn_id, rewrite, extra: str = "") -> None:
    """The one writer: a journal line and a pending count. Own try: it can never raise into the reply path."""
    try:
        k = _key(owner)
        with _lock:
            ctx = _turn_ctx.get(k) or {}
            rn = ctx.get("round") if round_no is None else round_no
            tid = ctx.get("turn") if turn_id is None else turn_id
            for book in (_ledger_pending, _ledger_total):
                per = book.setdefault(k, {})
                if rule not in per and len(per) >= _MAX_GUARDS:
                    per_rule = "overflow"
                else:
                    per_rule = rule
                row = per.setdefault(per_rule, [0, 0])
                row[0] += 1
                row[1] += int(chars)
        logger.warning("%s rule=%s chars=%d round=%s id=%s rewrite=%s%s", LEDGER_PREFIX, rule, int(chars),
                       "-" if rn is None else rn, tid or "-", "yes" if rewrite else "no", extra)
    except Exception:  # failsoft-ok: the audit record must never break the reply it describes
        pass


def record_round_text_mismatch(owner, stored_chars: int, rounds_chars: int, msg_id=None) -> None:
    """ORW-1259 (R5-3): the stored text and the joined round texts disagreed at save. One ledger line with both lengths; counted under its own rule name. Never raises."""
    _ledger_write(_MISMATCH_RULE, abs(int(stored_chars) - int(rounds_chars)), owner, None, msg_id, True, f" stored={int(stored_chars)} rounds={int(rounds_chars)}")


def take_ledger(owner) -> Dict[str, dict]:
    """The owner's pending ledger counts since the last call (consumed): {rule: {"cuts": n, "chars": n}}. The turn row takes them."""
    with _lock:
        per = _ledger_pending.pop(_key(owner), {})
    return {r: {"cuts": v[0], "chars": v[1]} for r, v in sorted(per.items())}


def ledger_snapshot(owner=None) -> Dict[str, dict]:
    """Counts since start, for one owner or (owner None) summed over all: {rule: {"cuts": n, "chars": n}}. Read only."""
    with _lock:
        books = [_ledger_total.get(_key(owner), {})] if owner is not None else list(_ledger_total.values())
        out: Dict[str, list] = {}
        for per in books:
            for r, v in per.items():
                o = out.setdefault(r, [0, 0])
                o[0] += v[0]
                o[1] += v[1]
    return {r: {"cuts": v[0], "chars": v[1]} for r, v in sorted(out.items())}


def record_cut(guard_id: str, text: str, owner=None, *, corrected: Optional[str] = None, chars: Optional[int] = None,
               round_no=None, turn_id=None, rewrite: bool = False) -> None:
    """Record one guard cut: guard id, sentence hash, chars removed. Never logs the text. Never raises."""
    try:
        n_chars = len(str(text or "")) if chars is None else int(chars)
        gid = str(guard_id)
        _ledger_write(gid, n_chars, owner, round_no, turn_id, rewrite)  # ORW-1259: the ledger line and count, first, in its own try
        with _lock:
            if gid not in _counts and len(_counts) >= _MAX_GUARDS:
                gid = "overflow"
            _counts[gid] = _counts.get(gid, 0) + 1
            _chars[gid] = _chars.get(gid, 0) + n_chars
            _turn_chars[_key(owner)] = _turn_chars.get(_key(owner), 0) + n_chars
            tl = _turn_cuts.setdefault(_key(owner), [])
            if len(tl) < _MAX_TURN_CUTS:
                tl.append(str(text or ""))
            if len(_last_guard) >= _MAX_HASHES:
                _last_guard.clear()
            _last_guard[sentence_hash(text)] = gid
            if "?" in str(text or ""):
                _question_cut[_key(owner)] = time.monotonic()
        from src import log_rings
        log_rings.record_soft_failure(f"guard:cut:{gid}", f"guard={gid} sha={sentence_hash(text)} chars={n_chars}", corrected=corrected, user=owner)
    except Exception:  # failsoft-ok: the audit record must never break the reply it describes
        pass


_would: Dict[str, int] = {}   # ORW-1360: rule name -> sentences an ordinary-chat rule WOULD have removed from game text (kept on a game turn; a count only)


def record_would_cut(rule: str, n: int = 1, owner=None) -> None:
    """ORW-1360: count sentences a rule that is off (or narrowed) on game turns would have matched. Rule name and number only, never the text; nothing is cut. Never raises."""
    try:
        if n <= 0:
            return
        with _lock:
            key = str(rule) if (str(rule) in _would or len(_would) < _MAX_GUARDS) else "overflow"
            _would[key] = _would.get(key, 0) + int(n)
        if owner is not None:  # ORW-1259: the ledger also journals a would-have-matched (nothing was cut), apart from the cut counts
            logger.info("%s-would rule=%s n=%d id=%s", LEDGER_PREFIX, key, int(n), (_turn_ctx.get(_key(owner)) or {}).get("turn") or "-")
    except Exception:  # failsoft-ok: a counter never breaks the reply
        pass


def would_snapshot() -> dict:
    with _lock:
        return dict(sorted(_would.items()))


def take_question_cut(owner) -> bool:
    """True once if a cut this turn removed a sentence carrying a question to the player (consumed, with a short expiry)."""
    try:
        with _lock:
            t = _question_cut.pop(_key(owner), None)
        return t is not None and (time.monotonic() - t) < _QUESTION_TTL_S
    except Exception:  # failsoft-ok: no retry offered
        return False


def take_turn_cuts(owner) -> list:
    """The texts the guards cut this turn (consumed). In memory only; the callers use them to ask whether a beat was VOICED by the model, never to show or log."""
    with _lock:
        _turn_chars.pop(_key(owner), None)
        return _turn_cuts.pop(_key(owner), [])


def turn_cut_chars(owner) -> int:
    """Characters the guards cut so far this turn (read only)."""
    with _lock:
        return _turn_chars.get(_key(owner), 0)


def heavy_cut(owner, shown_chars: int, *, min_cut: int = 200, ratio: float = 3.0) -> bool:
    """True when the guards removed most of the model's reply this turn (at least `min_cut` chars and `ratio` times what the player was shown): the answer is gone, not trimmed."""
    cut = turn_cut_chars(owner)
    return cut >= min_cut and cut >= ratio * max(0, int(shown_chars))


def cut_by(text: str) -> Optional[str]:
    """The id of the guard that last cut exactly this sentence, or None (not recorded: a structural cut such as the presence wall)."""
    with _lock:
        return _last_guard.get(sentence_hash(text))


def snapshot() -> dict:
    """{guard_id: {"cuts": n, "chars": n}} for the doctor / admin health."""
    with _lock:
        return {g: {"cuts": _counts[g], "chars": _chars.get(g, 0)} for g in sorted(_counts)}


def reset_for_tests() -> None:
    with _lock:
        _counts.clear()
        _chars.clear()
        _question_cut.clear()
        _turn_cuts.clear()
        _turn_chars.clear()
        _last_guard.clear()
        _would.clear()
        _turn_ctx.clear()
        _ledger_pending.clear()
        _ledger_total.clear()
