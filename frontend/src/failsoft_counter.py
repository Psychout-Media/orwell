"""ORW-1026: a counted, rate-limited home for the formerly silent ``except Exception: pass`` sites.

A site that must not break the turn still must not vanish: it calls ``note(site, exc)``. The first hit of a
site and then at most one hit per ``_LOG_EVERY_S`` seconds are logged (WARNING, class name only: never the
message text, which may carry player or cast content); every hit is counted. The counts are also written to ``<DATA_DIR>/failsoft.json`` (at most every
``_WRITE_EVERY_S``), which is what the doctor prints: it never talks to the running app.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from typing import Dict, Optional

logger = logging.getLogger(__name__)

_LOG_EVERY_S = 300.0
_lock = threading.Lock()
_counts: Dict[str, int] = {}
_last_log: Dict[str, float] = {}
_last_class: Dict[str, str] = {}
_WRITE_EVERY_S = 30.0
_last_write = [0.0]
_started = time.time()
_MODE = 0o644      # readable by the doctor and the login panel run as another user (mkstemp alone makes it 0600)
_MAX_SITES = 1000  # bounded: a bug that mints ids cannot grow this without limit


def note(site: str, exc: Optional[BaseException] = None) -> None:
    """Count one swallowed failure at ``site`` and log it, rate-limited. Never raises."""
    try:
        now = time.monotonic()
        cls = type(exc).__name__ if exc is not None else "unknown"
        with _lock:
            if site not in _counts and len(_counts) >= _MAX_SITES:
                site = "overflow"
            n = _counts.get(site, 0) + 1
            _counts[site] = n
            _last_class[site] = cls
            last = _last_log.get(site)
            due = last is None or (now - last) >= _LOG_EVERY_S
            if due:
                _last_log[site] = now
        if due:
            logger.warning("[failsoft] %s swallowed %s (count=%d; logged at most every %ds per site)", site, cls, n, int(_LOG_EVERY_S))
        _write(now, force=due)
    except Exception:  # noqa: BLE001 - failsoft-ok: the counter itself must never break the caller
        pass


def counts_path() -> str:
    from src.constants import DATA_DIR
    return os.environ.get("ORWELL_FAILSOFT_FILE") or os.path.join(DATA_DIR, "failsoft.json")


def ensure_file() -> bool:
    """At app start: create the counts file with no sites when it is missing, so a missing file on a running box means the front end cannot write
    there, never "nothing failed yet". An existing file is left as it is (a standby front end starting beside the live one must not wipe the live
    counts). Logs one line, so the journal shows this logger is heard. Returns whether the file exists afterwards. Never raises."""
    try:
        path = counts_path()
        if not os.path.exists(path):
            if not os.path.isdir(os.path.dirname(path)):
                logger.warning("[failsoft] no folder for the counts file %s; swallowed failures are logged only", os.path.basename(path))
                return False
            # Its own temp name (never the one _write uses), and created with a hard link, which fails if the file exists by then: a live front end that
            # wrote its first counts between the check above and here keeps them (a rename would overwrite them with an empty map).
            body = json.dumps({"since": int(_started), "sites": {}})
            fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".start.tmp", dir=os.path.dirname(path))
            try:
                os.fchmod(fd, _MODE)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(body)
                try:
                    os.link(tmp, path)
                except FileExistsError:
                    pass
                except OSError:   # a filesystem without hard links: an exclusive create, which also never replaces a file that is there
                    try:
                        xfd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, _MODE)
                    except FileExistsError:
                        pass
                    else:
                        os.fchmod(xfd, _MODE)   # the create mode passes through the service's umask (UMask=0077); fchmod does not
                        with os.fdopen(xfd, "w", encoding="utf-8") as fh:
                            fh.write(body)
            finally:
                os.remove(tmp)
        try:   # a file an earlier build made 0600 (mkstemp) becomes readable again at start, not only after the next counted failure
            st = os.stat(path)
            if st.st_uid == os.geteuid() and (st.st_mode & 0o777) != _MODE:
                os.chmod(path, _MODE)
        except OSError:
            pass
        logger.info("[failsoft] counting swallowed failures in %s", os.path.basename(path))
        return True
    except Exception as exc:  # noqa: BLE001 - failsoft-ok: start-up must never fail on the counts file; the line says it could not be written
        logger.warning("[failsoft] counts file not writable (%s); swallowed failures are logged only", type(exc).__name__)
        return False


def _write(now: float, *, force: bool) -> None:
    """The counts to disk (site ids, numbers and exception class names only). Never raises."""
    try:
        with _lock:
            if not force and now - _last_write[0] < _WRITE_EVERY_S:
                return
            _last_write[0] = now
        path = counts_path()
        if not os.path.isdir(os.path.dirname(path)):
            return
        fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".tmp", dir=os.path.dirname(path))   # unique per call: two threads never share one
        try:
            os.fchmod(fd, _MODE)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"since": int(_started), "sites": snapshot()}, fh)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
    except Exception:  # noqa: BLE001 - failsoft-ok: the file is a convenience; the log line above already said it
        pass


def snapshot() -> Dict[str, Dict[str, object]]:
    """Per-site counts and the last exception class, for the doctor and tests."""
    with _lock:
        return {s: {"count": c, "last_class": _last_class.get(s, "")} for s, c in sorted(_counts.items())}


def reset_for_tests() -> None:
    with _lock:
        _counts.clear()
        _last_log.clear()
        _last_class.clear()
