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
            if "?" in str(text or ""):
                _question_cut[_key(owner)] = time.monotonic()
        from src import log_rings
        log_rings.record_soft_failure(f"guard:cut:{gid}", f"guard={gid} sha={sentence_hash(text)} chars={n_chars}", corrected=corrected, user=owner)
    except Exception:  # failsoft-ok: the audit record must never break the reply it describes
        pass


def take_question_cut(owner) -> bool:
    """True once if a cut this turn removed a sentence carrying a question to the player (consumed, with a short expiry)."""
    try:
        with _lock:
            t = _question_cut.pop(_key(owner), None)
        return t is not None and (time.monotonic() - t) < _QUESTION_TTL_S
    except Exception:  # failsoft-ok: no retry offered
        return False


def snapshot() -> dict:
    """{guard_id: {"cuts": n, "chars": n}} for the doctor / admin health."""
    with _lock:
        return {g: {"cuts": _counts[g], "chars": _chars.get(g, 0)} for g in sorted(_counts)}


def reset_for_tests() -> None:
    with _lock:
        _counts.clear()
        _chars.clear()
        _question_cut.clear()
