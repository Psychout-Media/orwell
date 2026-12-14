"""ORW-1475: how this front end's first real turns went, for the post-takeover watch of an in-place update (deploy/orwell_switch.py reads it from /api/admin/fe-state).

A turn counts as failed only when the chat stream's generator itself raised (a fault in this build: orwell_stream_failure.guard_stream turns that into the neutral retryable
error). A provider refusal, a timeout or a player who closed the page never gets here, so a provider outage cannot send an update back. `firstOutcome` is the first
real turn's result and stays fixed. Counts and one word only: no game or chat content. Never raises."""
from __future__ import annotations

import threading
from typing import Any, Dict, Optional

_LOCK = threading.Lock()
_OK = 0
_FAILED = 0
_FIRST: Optional[str] = None


def note(ok: bool) -> None:
    global _OK, _FAILED, _FIRST
    with _LOCK:
        if ok:
            _OK += 1
        else:
            _FAILED += 1
        if _FIRST is None:
            _FIRST = "ok" if ok else "failed"


def snapshot() -> Dict[str, Any]:
    with _LOCK:
        return {"ok": _OK, "failed": _FAILED, "firstOutcome": _FIRST}


def reset() -> None:
    global _OK, _FAILED, _FIRST
    with _LOCK:
        _OK, _FAILED, _FIRST = 0, 0, None
