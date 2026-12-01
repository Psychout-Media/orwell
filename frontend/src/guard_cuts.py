"""ORW-1208: every reply-guard cut is recorded and counted, so the cut rate is auditable.

A guard that deletes narration (a sentence, a speaker paragraph, the rest of a scene) calls ``record_cut``. The line carries the guard id, a short
hash of the removed text and the characters removed, never the text itself (narration is player and cast content). Each cut is also a RED-eligible
soft-failure event (``log_rings.record_soft_failure``) and is counted per guard in ``snapshot()``.

``record_cut`` also remembers, per owner, that a cut sentence carried a question to the player; the agent loop uses ``take_question_cut`` to ask the
model for one corrected re-voice instead of leaving the reply without its closing question. Fail-open: nothing here can hurt a turn.
"""
from __future__ import annotations

import hashlib
import threading
import time
from typing import Dict, Optional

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


def record_cut(guard_id: str, text: str, owner=None, *, corrected: Optional[str] = None, chars: Optional[int] = None) -> None:
    """Record one guard cut: guard id, sentence hash, chars removed. Never logs the text. Never raises."""
    try:
        n_chars = len(str(text or "")) if chars is None else int(chars)
        gid = str(guard_id)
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


def record_would_cut(rule: str, n: int = 1) -> None:
    """ORW-1360: count sentences a rule that is off (or narrowed) on game turns would have matched. Rule name and number only, never the text; nothing is cut. Never raises."""
    try:
        if n <= 0:
            return
        with _lock:
            key = str(rule) if (str(rule) in _would or len(_would) < _MAX_GUARDS) else "overflow"
            _would[key] = _would.get(key, 0) + int(n)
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
