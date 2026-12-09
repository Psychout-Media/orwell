"""ORW-223 part C, slice C2 - time-to-first-word (TTFW) logging. Always on, fail-soft, near zero cost.

The clock starts when the player's message reaches the turn's context build (``arrived``; ORW-1561: it used to start at the agent loop, after the message had already been
read and acted on, so the wait was under-reported). The agent loop stamps when the first non-empty narrator delta (reasoning excluded)
reaches the consumer. ``ttfw_ms`` goes into a bounded in-memory ring and one JSONL line per narrated turn.

JSONL line (``<DATA_DIR>/ttfw.jsonl``, append-only, ids / ints ONLY - no narration, no names)::

    {"ts": float epoch, "sid": 10-hex sha1 of the session id | null, "ttfw_ms": int, "whole_ms": int, "pre_ms": int | null}
    (whole_ms: ORW-1276, message to the whole reply handed to the client; pre_ms: ORW-1561, the part before the agent loop: reading the message, the acts, the context)

Nothing here can affect a turn: every failure is swallowed.
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import os
import threading
import time
from collections import deque
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

RING_MAX = 200

_RING: "deque[dict]" = deque(maxlen=RING_MAX)
_LOCK = threading.Lock()
CURRENT: "contextvars.ContextVar[Optional[TurnRecord]]" = contextvars.ContextVar("ttfw_turn", default=None)


def jsonl_path() -> str:
    """``ORWELL_TTFW_FILE`` (tests / a custom spot) else ``<DATA_DIR>/ttfw.jsonl``."""
    p = os.environ.get("ORWELL_TTFW_FILE")
    if p:
        return p
    from src.constants import DATA_DIR
    return os.path.join(DATA_DIR, "ttfw.jsonl")


def ring() -> list:
    with _LOCK:
        return list(_RING)


def clear_ring() -> None:
    with _LOCK:
        _RING.clear()


#: ORW-1561: session hash -> when its message arrived; taken by the next ``begin_turn`` of that session. A stamp older than ARRIVAL_MAX_S belonged to a turn that never ran.
_ARRIVED: dict = {}
ARRIVAL_MAX_S = 300.0


def arrived(session_id: Any, clock: Callable[[], float] = time.monotonic) -> None:
    key = _hash(session_id)
    if key is None:
        return
    with _LOCK:
        if len(_ARRIVED) > RING_MAX:
            _ARRIVED.clear()
        _ARRIVED[key] = clock()


class TurnRecord:
    """One turn's stamps. ``clock`` is injectable (monotonic seconds) so TTFW is testable."""

    def __init__(self, session_id: Any = None, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.session_id = session_id
        began = clock()
        with _LOCK:
            at = _ARRIVED.pop(_hash(session_id), None)
        if at is not None and not 0 <= began - at <= ARRIVAL_MAX_S:
            at = None
        self.t_turn_start: float = began if at is None else at
        self.pre_ms: Optional[int] = None if at is None else int(round((began - at) * 1000))
        self.t_first_word: Optional[float] = None
        self.t_whole: Optional[float] = None  # ORW-1276: the whole reply has left the loop (the stream's end)

    def whole_reply(self) -> None:
        if self.t_whole is None:
            self.t_whole = self.clock()

    @property
    def whole_ms(self) -> Optional[int]:
        """ORW-1276 (TC-0.17): message to the whole reply handed to the client, in ms; None until the stream ends."""
        if self.t_whole is None:
            return None
        return max(0, int(round((self.t_whole - self.t_turn_start) * 1000)))

    def first_word(self) -> None:
        if self.t_first_word is None:
            self.t_first_word = self.clock()

    @property
    def ttfw_ms(self) -> Optional[int]:
        if self.t_first_word is None:
            return None
        return max(0, int(round((self.t_first_word - self.t_turn_start) * 1000)))

    def line(self) -> dict:
        return {
            "ts": round(time.time(), 3),
            "sid": _hash(self.session_id),
            "ttfw_ms": self.ttfw_ms,
            "whole_ms": self.whole_ms,
            "pre_ms": self.pre_ms,
        }


def _hash(v: Any) -> Optional[str]:
    if v is None or v == "":
        return None
    return hashlib.sha1(str(v).encode("utf-8", "replace")).hexdigest()[:10]


def begin_turn(session_id: Any = None, clock: Callable[[], float] = time.monotonic) -> tuple:
    """-> (record, token). Binds the record to this task's context; ``end_turn`` resets it."""
    rec = TurnRecord(session_id, clock)
    return rec, CURRENT.set(rec)


def note_stream_event(rec: Optional[TurnRecord], evt: Any) -> None:
    """Stamp the first narrator DELTA with non-empty text (reasoning excluded) - what the player first sees. Cheap after the first hit."""
    if rec is None or rec.t_first_word is not None or not isinstance(evt, str) or '"delta"' not in evt:
        return
    try:
        body = evt[evt.index("{"):evt.rindex("}") + 1] if "{" in evt else ""
        data = json.loads(body)
        d = data.get("delta") if isinstance(data, dict) else None
        if isinstance(d, str) and d.strip() and not data.get("thinking"):
            rec.first_word()
    except Exception:  # failsoft-ok: instrumentation must never touch the stream
        return


#: ORW-1252 review fix: the JSONL file is bounded like the sync ledger (which keeps the newest rows per user): past ``JSONL_MAX_BYTES`` the writer keeps only the newest
#: ``JSONL_KEEP_LINES`` lines, and the reader looks at a bounded tail (seek from the end), so a health poll costs the same all season.
JSONL_MAX_BYTES = 1_000_000
JSONL_KEEP_LINES = 4000
_TAIL_BYTES_PER_LINE = 128


def _tail_lines(path: str, max_lines: int) -> "list[bytes]":
    """The last ``max_lines`` complete lines of ``path`` (one implementation, in the stdlib-only report module)."""
    from src import orwell_accuracy_report
    return orwell_accuracy_report.tail_lines(path, max_lines)


def median_ttfw_ms(max_lines: int = 2000) -> Optional[int]:
    """ORW-1252: the median ``ttfw_ms`` of the last ``max_lines`` timing lines (None when there are none). Never raises."""
    try:
        from src import orwell_accuracy_report
        return orwell_accuracy_report.median_ttfw_ms(jsonl_path(), max_lines)
    except Exception:  # failsoft-ok: no timing file yet
        return None


def _trim_jsonl(path: str) -> None:
    """Keep only the newest ``JSONL_KEEP_LINES`` lines once the file passes ``JSONL_MAX_BYTES``. Caller holds ``_LOCK``."""
    if os.path.getsize(path) <= JSONL_MAX_BYTES:
        return
    keep = _tail_lines(path, JSONL_KEEP_LINES)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(b"\n".join(keep) + b"\n")
    os.replace(tmp, path)


def end_turn(rec: Optional[TurnRecord], token: Any = None) -> Optional[dict]:
    """Write the turn line (ring + JSONL) if the turn was narrated. Never raises."""
    line = None
    try:
        if rec is not None and rec.t_first_word is not None:
            rec.whole_reply()  # ORW-1276: the stream is over; the whole reply is out
            line = rec.line()
            with _LOCK:
                _RING.append(line)
            try:
                path = jsonl_path()
                os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
                with _LOCK:
                    with open(path, "a", encoding="utf-8") as f:
                        f.write(json.dumps(line, separators=(",", ":")) + "\n")
                    _trim_jsonl(path)
            except Exception as e:  # failsoft-ok: a full disk must not hurt the turn
                logger.debug("ttfw: jsonl write failed: %s", e)
    except Exception as e:  # failsoft-ok
        logger.debug("ttfw: end_turn failed: %s", e)
    try:
        if token is not None:
            CURRENT.reset(token)
    except Exception:  # failsoft-ok: reset from a different context (generator closed elsewhere)
        pass
    return line
