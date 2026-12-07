"""ORW-1461: the event-loop lag guard.

On 12-04 every request stalled about 1.4 s in one burst when cast authoring finished: a synchronous call held the
event loop. This guard names such a call the next time it happens, instead of leaving it to a guess. A heartbeat task
on the loop stamps the time every BEAT_S; a daemon thread watches the stamp. When the loop is late by more than
`threshold_s` (default 250 ms), the thread captures the loop thread's stack (once per stall), and when the loop
answers again it logs ONE warning: how long it was blocked and the frames of this app that held it.

Cheap (one stamp every 50 ms, one thread that sleeps), observational only, and never raises into the app.
`stalls()` keeps the last few records for tests and the admin page.
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
import threading
import time
import traceback
from typing import Optional

logger = logging.getLogger(__name__)

BEAT_S = 0.05
DEFAULT_THRESHOLD_S = 0.25
_KEEP = 20


def _threshold() -> float:
    try:
        return max(0.05, float(os.getenv("LOOP_LAG_GUARD_S", DEFAULT_THRESHOLD_S)))
    except ValueError:
        return DEFAULT_THRESHOLD_S


def _app_frames(frame, limit: int = 8) -> list:
    """The innermost frames that belong to this app (src/, routes/, app.py), innermost last, plus the leaf."""
    stack = traceback.extract_stack(frame)
    ours = [f for f in stack if os.sep + "src" + os.sep in f.filename or os.sep + "routes" + os.sep in f.filename
            or f.filename.endswith(os.sep + "app.py")]
    out = [f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" for f in ours[-limit:]]
    if stack:
        leaf = stack[-1]
        out.append(f"(leaf) {os.path.basename(leaf.filename)}:{leaf.lineno} {leaf.name}")
    return out


class LoopLagGuard:
    def __init__(self, threshold_s: Optional[float] = None) -> None:
        self.threshold_s = threshold_s if threshold_s is not None else _threshold()
        self.beat = time.monotonic()
        self.loop_thread: Optional[int] = None
        self.records: list = []
        self.max_lag_s = 0.0
        # How late the watcher THREAD itself was woken (a thread that only sleeps): scheduler starvation on a loaded host, which a synchronous call on the loop does not cause. Lets a reader tell "the host was starved" from "a call held the loop".
        self.max_watch_oversleep_s = 0.0
        self._stop = threading.Event()
        self._task: Optional[asyncio.Task] = None
        self._thread: Optional[threading.Thread] = None

    async def _heartbeat(self) -> None:
        while not self._stop.is_set():
            now = time.monotonic()
            self.max_lag_s = max(self.max_lag_s, now - self.beat - BEAT_S)
            self.beat = now
            await asyncio.sleep(BEAT_S)

    def _watch(self) -> None:
        stalled_since = None
        frames: list = []
        stall_over = 0.0
        woke = time.monotonic()
        while not self._stop.wait(BEAT_S / 2):
            now = time.monotonic()
            over = max(0.0, now - woke - BEAT_S / 2)
            woke = now
            self.max_watch_oversleep_s = max(self.max_watch_oversleep_s, over)
            late = now - self.beat
            if late > self.threshold_s:
                if stalled_since is not None:
                    stall_over = max(stall_over, over)
                if stalled_since is None:
                    stall_over = over
                    stalled_since = self.beat
                    try:
                        frames = _app_frames(sys._current_frames().get(self.loop_thread))
                    except Exception:  # failsoft-ok: observability (a stack read must never break the guard)
                        frames = []
            elif stalled_since is not None:
                blocked = self.beat - stalled_since
                rec = {"at": time.time(), "blocked_s": round(blocked, 3), "host_delay_s": round(stall_over, 3), "frames": frames}
                self.records = (self.records + [rec])[-_KEEP:]
                logger.warning("[loop-lag] the event loop was blocked %.0f ms (guard %.0f ms); held by: %s",
                               blocked * 1000, self.threshold_s * 1000, " <- ".join(reversed(frames)) or "unknown")
                stalled_since, frames, stall_over = None, [], 0.0

    def start(self) -> None:
        loop = asyncio.get_running_loop()
        self.loop_thread = threading.get_ident()
        self.beat = time.monotonic()
        self._task = loop.create_task(self._heartbeat())
        self._thread = threading.Thread(target=self._watch, name="loop-lag-guard", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._task is not None and not self._task.done():
            self._task.cancel()


_GUARD: Optional[LoopLagGuard] = None


def start() -> Optional[LoopLagGuard]:
    """Start the process guard on the running loop (idempotent). LOOP_LAG_GUARD_S=0 turns it off."""
    global _GUARD
    if os.getenv("LOOP_LAG_GUARD_S", "").strip() == "0":
        return None
    if _GUARD is None:
        try:
            _GUARD = LoopLagGuard()
            _GUARD.start()
        except Exception as e:  # failsoft-ok: observability (the app runs without the guard)
            logger.info("[loop-lag] guard not started: %s", e)
            _GUARD = None
    return _GUARD


def stop() -> None:
    global _GUARD
    if _GUARD is not None:
        _GUARD.stop()
        _GUARD = None


def held_s(guard) -> float:
    """The longest the loop was held by the app itself: the worst lag minus the worst moment the host starved the watcher thread (a loaded box delays every thread, a synchronous call delays only the loop)."""
    return max(0.0, guard.max_lag_s - guard.max_watch_oversleep_s)


def real_stalls(guard, threshold_s: float) -> list:
    """The guard's records that are not explained by host starvation: still blocked past the threshold once the watcher's own delay is taken off."""
    return [r for r in guard.records if r["blocked_s"] - r.get("host_delay_s", 0.0) >= threshold_s]


def stalls() -> list:
    return list(_GUARD.records) if _GUARD is not None else []
