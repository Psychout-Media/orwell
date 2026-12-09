"""ORW-406: a tiny "is a turn in flight?" signal for the updater.

The updater (root) reads <data>/turns-in-flight just before it restarts the services, and waits (bounded)
until it says 0. The file holds one integer: the number of chat streams currently registered. It carries no
game or chat content. Best-effort: a write failure never affects a turn.
"""
import logging
import math
import os
import threading
import time
from typing import Any, Dict, List, Optional

from src.constants import DATA_DIR

SIGNAL_NAME = "turns-in-flight"
HOLD_NAME = "turns-hold"            # ORW-461: written by the updater (root) to say "hold new turns": `until=<epoch seconds>`
HOLD_RETRY_AFTER_MS = 2000
_HOLD_MAX_AHEAD_S = 3600            # a hold stamped further ahead than this is not believed (a corrupt or hostile file must not wedge the game)
_warned_unreadable = False
_ADMIT_TTL_S = 15.0                 # an admitted turn that never registers (it failed first) stops counting after this long


def _instance() -> str:
    """ORW-1475: set (ORWELL_FE_INSTANCE) when two front ends share one data dir during an in-place update: each writes its OWN count file, so neither overwrites the other's."""
    raw = os.environ.get("ORWELL_FE_INSTANCE", "").strip()
    return "".join(c for c in raw if c.isalnum() or c in "-_")[:32]


def signal_path() -> str:
    name = SIGNAL_NAME + (("." + _instance()) if _instance() else "")
    return os.path.join(os.environ.get("ORWELL_INFLIGHT_DIR") or DATA_DIR, name)


def read_total_in_dir(directory: str) -> Optional[int]:
    """The sum of every front end's count in `directory` (the plain file and each `turns-in-flight.<instance>`), or None when none is readable. What the updater and the switch read."""
    total, seen = 0, False
    try:
        names = [n for n in os.listdir(directory) if n == SIGNAL_NAME or (n.startswith(SIGNAL_NAME + ".") and ".tmp" not in n)]
    except OSError:
        return None
    for n in names:
        try:
            with open(os.path.join(directory, n), "r", encoding="utf-8") as fh:
                total += max(0, int(fh.read(32).strip() or "0"))
                seen = True
        except (OSError, ValueError):
            return None   # an unreadable count is "unknown", never "0": the caller waits or retries
    return total if seen else None


def current_total() -> int:
    """This process's own count right now (turn streams, admissions and after-reply work)."""
    with _lock:
        return _total_locked()


def hold_path() -> str:
    # The ROOT-owned run dir (the updater's own, like deploy/orwell-live-game.sh ORWELL_RUN_DIR), never the data dir: the service user may read the hold but can never write or
    # swap it, so root never writes through a path that user controls.
    return os.path.join(os.environ.get("ORWELL_RUN_DIR") or "/run/orwell", HOLD_NAME)


def hold_until(now: Optional[float] = None) -> Optional[float]:
    """The epoch second the updater's hold lasts until, or None when no hold is in force (no file, unreadable, malformed, expired, or stamped absurdly far ahead)."""
    now = time.time() if now is None else now
    try:
        with open(hold_path(), "r", encoding="utf-8") as fh:
            text = fh.read(256)
    except FileNotFoundError:
        return None
    except OSError as exc:
        # The hold exists but this process cannot read it (a permissions slip): say so once, because the alternative is a hold that silently never takes effect.
        global _warned_unreadable
        if not _warned_unreadable:
            _warned_unreadable = True
            logging.getLogger(__name__).warning("[orwell] the update hold %s exists but cannot be read (%s): new turns are NOT being held", hold_path(), exc)
        return None
    for line in text.splitlines():
        if line.startswith("until="):
            try:
                until = float(line[6:].strip())
            except ValueError:
                return None
            if not math.isfinite(until) or until <= now or until - now > _HOLD_MAX_AHEAD_S:
                return None
            return until
    return None


def hold_retry_ms() -> int:
    """How long the page should wait before re-sending a refused turn. The updater's hold file may carry `retry_ms=<ms>` (an in-place switch is over in well under a second, so it asks for 500);
    absent or malformed: HOLD_RETRY_AFTER_MS. Clamped to 500..5000 (the page clamps the same way)."""
    try:
        with open(hold_path(), "r", encoding="utf-8") as fh:
            text = fh.read(256)
    except OSError:
        return HOLD_RETRY_AFTER_MS
    for line in text.splitlines():
        if line.startswith("retry_ms="):
            try:
                return min(5000, max(500, int(line[9:].strip())))
            except ValueError:
                return HOLD_RETRY_AFTER_MS
    return HOLD_RETRY_AFTER_MS


# A turn that passed the hold check is counted as in flight from that moment until its stream registers in the registry below, so there is no gap in which the updater reads
# "0 in flight" while a turn it did not refuse is about to start. Keyed by the turn's clientMsgId, one stamp per admission: the same clientMsgId admitted twice (a re-send queued
# behind the first) counts twice, and each registration releases one (review of #2805).
_admitting: Dict[str, List[float]] = {}
# An admission that outlived the TTL before it registered (a turn queued behind a long run) no longer counts, but it is remembered here for a while: when it does register, its
# admit_end releases THIS record, oldest first, never a newer admission's live stamp under the same clientMsgId (review of #2854).
_expired: Dict[str, List[float]] = {}
_EXPIRED_KEEP_S = 600.0
# ORW-491: an admission whose turn is QUEUED behind a running one (agent_runs.start(queue=True)) is pinned: it counts for as long as that queued run is alive, however long the run
# ahead of it takes, and is released by the run's own end (admit_release_pinned). The TTL is only the backstop for an admission with no live queued run behind it.
_pinned: set = set()   # (key, stamp) of pinned admissions
_registry_size = 0
# ORW-1355: after-reply work (the turn's record, its fold settle) outlives the reply stream: it runs as a task after the stream registry entry is gone. It counts as in flight until it ends,
# so the updater never reads "0" while the bookkeeping of a reply the player has just read is still running.
_tail_count = 0
_lock = threading.Lock()


def _total_locked() -> int:
    now = time.monotonic()
    for k in list(_admitting):
        live = [t for t in _admitting[k] if now - t <= _ADMIT_TTL_S or (k, t) in _pinned]
        dead = [t for t in _admitting[k] if now - t > _ADMIT_TTL_S and (k, t) not in _pinned]
        if dead:
            _expired.setdefault(k, []).extend(dead)
        if live:
            _admitting[k] = live
        else:
            del _admitting[k]
    for k in list(_expired):
        keep = [t for t in _expired[k] if now - t <= _EXPIRED_KEEP_S]
        if keep:
            _expired[k] = keep
        else:
            del _expired[k]
    for pk in [p for p in _pinned if p[1] not in _admitting.get(p[0], ())]:
        _pinned.discard(pk)
    return _registry_size + _tail_count + sum(len(v) for v in _admitting.values())


def admit_begin(token: Optional[str]) -> str:
    """Count one admission under `token` (an anonymous key when there is none) and publish the new total. Returns the key the admission is held under."""
    key = token or f"anon-{time.monotonic()}"
    with _lock:
        _admitting.setdefault(key, []).append(time.monotonic())
        publish_inflight(_total_locked())   # under the lock: a concurrent publish can never overwrite this count with an older total
    return key


def admit_end(token: Optional[str]) -> None:
    if not token:
        return
    with _lock:
        _total_locked()   # move any admission past the TTL into _expired first, so the release below is the OLDEST admission's own
        old = _expired.get(token)
        if old:
            old.pop(0)
            if not old:
                del _expired[token]
            publish_inflight(_total_locked())
            return
        stamps = _admitting.get(token)
        if not stamps:
            return
        _pinned.discard((token, stamps.pop(0)))   # handed over to the registry: its pin (if any) is spent
        if not stamps:
            del _admitting[token]
        publish_inflight(_total_locked())


def admit_pin(key: str) -> Optional[float]:
    """Pin the admission just made under `key` (the newest): it stops expiring while its queued run is alive. Returns its stamp (the handle for admit_release_pinned), or None."""
    with _lock:
        stamps = _admitting.get(key)
        if not stamps:
            return None
        _pinned.add((key, stamps[-1]))
        return stamps[-1]


def admit_release_pinned(key: str, stamp: Optional[float]) -> None:
    """Release exactly the pinned admission `stamp` under `key`, once. A no-op when it was already handed over to the registry (admit_end popped it) or already released."""
    if stamp is None:
        return
    with _lock:
        if (key, stamp) not in _pinned:
            return
        _pinned.discard((key, stamp))
        stamps = _admitting.get(key)
        if stamps and stamp in stamps:
            stamps.remove(stamp)
            if not stamps:
                del _admitting[key]
        publish_inflight(_total_locked())


def _admit_cancel(key: str) -> None:
    """Withdraw the admission just made under `key` (refused by the second look at the hold): its own stamp, the newest, never an older one."""
    with _lock:
        stamps = _admitting.get(key)
        if stamps:
            stamps.pop()
            if not stamps:
                del _admitting[key]
        publish_inflight(_total_locked())


_retired = False


def retire() -> None:
    """ORW-1475: this front end has given the public socket to its successor and is about to exit: every new turn from now on is refused as held (the page re-sends it, to the successor)."""
    global _retired
    _retired = True


def check_and_admit(token: Optional[str]) -> Optional[float]:
    """The one admission gate for a new chat turn. Returns the epoch second the hold lasts until when the turn must be REFUSED (nothing has started, so the client may re-send it
    unchanged), or None when it is admitted (and now counted as in flight until its stream registers)."""
    if _retired:
        return time.time() + 2.0
    until = hold_until()
    if until is not None:
        return until
    key = admit_begin(token)
    # Review of #2805: the hold may have been written between the check above and the count being published. Read it again AFTER the count is on disk: either this read sees
    # the hold (refuse, nothing started) or the hold was written after the count, so the updater, which reads the count after writing the hold, sees this turn.
    until = hold_until()
    if until is not None:
        _admit_cancel(key)
        return until
    return None


def track_tail(task: Any) -> None:
    """Count `task` (an asyncio task of a turn's after-reply work) as in flight until it ends, however it ends (done, failed, cancelled)."""
    global _tail_count
    with _lock:
        _tail_count += 1
        publish_inflight(_total_locked())

    def _end(_t: Any) -> None:
        global _tail_count
        with _lock:
            _tail_count = max(0, _tail_count - 1)
            publish_inflight(_total_locked())
    task.add_done_callback(_end)


def shutdown_grace_s() -> float:
    """How long the stop handler lets running turns finish their work (seconds). ORWELL_SHUTDOWN_GRACE_S, clamped 0..15; default 12, so uvicorn's graceful window (10 s) plus this stays under TimeoutStopSec (30 s)."""
    try:
        v = float(os.environ.get("ORWELL_SHUTDOWN_GRACE_S", "12"))
    except ValueError:
        v = 12.0
    return min(15.0, max(0.0, v)) if math.isfinite(v) else 12.0


async def wait_idle(grace_s: float, poll_s: float = 0.1) -> int:
    """Wait up to `grace_s` seconds for every turn and its after-reply work to end. Returns how many are still counted when it gives up (0 = idle)."""
    import asyncio
    deadline = time.monotonic() + max(0.0, grace_s)
    while True:
        with _lock:
            n = _total_locked()
        if n <= 0 or time.monotonic() >= deadline:
            return n
        await asyncio.sleep(poll_s)


def publish_inflight(count: int) -> None:
    path = signal_path()
    tmp = f"{path}.tmp{os.getpid()}"
    try:
        with open(tmp, "w") as fh:
            fh.write(f"{int(count)}\n")
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


class InflightRegistry(dict):
    """A dict of active streams that republishes its size whenever a stream is added or removed."""

    def _publish(self) -> None:
        global _registry_size
        with _lock:
            _registry_size = len(self)
            publish_inflight(_total_locked())

    def __setitem__(self, key: Any, value: Any) -> None:
        super().__setitem__(key, value)
        self._publish()

    def __delitem__(self, key: Any) -> None:
        super().__delitem__(key)
        self._publish()

    def pop(self, *args: Any) -> Any:
        had = args[0] in self
        out = super().pop(*args)
        if had:
            self._publish()
        return out

    def clear(self) -> None:
        super().clear()
        self._publish()
