"""ORW-1475: the front end's standby mode, for an in-place update.

An update starts the NEW front end beside the live one, on a private port, in STANDBY: it answers its health and state routes and can serve a request, but it runs none of
the startup work that must happen in exactly one process (the task scheduler, the season-checklist resume, the portrait reconciler and upgrader, the bg monitor, the flag
watchers, the "Nobody/Incognito" purge). At the switch the updater's slot manager writes a promote flag; the standby sees it, runs that work once (the same code a normal boot runs)
and is then the live front end.

Only the second process of an update has ORWELL_FE_STANDBY=1 (deploy/orwell_slot.py sets it): an ordinary boot is unchanged. This module holds no game logic and no secrets.
"""
import asyncio
import logging
import os
import time
from typing import Awaitable, Callable, Dict, Optional

logger = logging.getLogger(__name__)

PROMOTE_POLL_S = 0.1


# ships-off: ORW-1475 a process role, not a feature: only the second front end of an in-place update is started with it (deploy/orwell_slot.py).
def standby_enabled(env: Optional[Dict[str, str]] = None) -> bool:
    e = os.environ if env is None else env
    return str(e.get("ORWELL_FE_STANDBY", "")).strip().lower() in ("1", "true", "yes", "on")


def instance_id(env: Optional[Dict[str, str]] = None) -> str:
    """Names this front end's own files (its in-flight count, its promote flag): letters, digits, dash and underscore only."""
    e = os.environ if env is None else env
    raw = str(e.get("ORWELL_FE_INSTANCE", "")).strip()
    return "".join(c for c in raw if c.isalnum() or c in "-_")[:32]


def promote_flag_path(env: Optional[Dict[str, str]] = None) -> str:
    """The file whose existence means "promote now". ORWELL_FE_PROMOTE_FLAG, else <ORWELL_RUN_DIR or /run/orwell>/promote-<instance>. The run dir is root-owned: only the updater writes it."""
    e = os.environ if env is None else env
    explicit = str(e.get("ORWELL_FE_PROMOTE_FLAG", "")).strip()
    if explicit:
        return explicit
    return os.path.join(str(e.get("ORWELL_RUN_DIR") or "/run/orwell"), "promote-" + (instance_id(e) or "fe"))


class State:
    """What this process is: standby (waiting), promoted (live), or a plain boot (neither)."""

    def __init__(self) -> None:
        self.standby = False
        self.promoted = False
        self.promoted_at: Optional[float] = None
        self.activated = False       # the start-up work has run (a standby is ready to take the public socket)
        self.failed: Optional[str] = None
        self.took_public = False     # set by the launcher once this process accepts on the public socket
        self.retired = False         # set by the launcher once this process has given the public socket away

    def as_dict(self) -> Dict[str, object]:
        return {"standby": self.standby, "promoted": self.promoted, "promotedAt": self.promoted_at, "activated": self.activated, "failed": self.failed, "tookPublic": self.took_public, "retired": self.retired}


STATE = State()


async def watch_promote(activate: Callable[[], Awaitable[None]], *, flag: Optional[str] = None, poll_s: float = PROMOTE_POLL_S) -> bool:
    """Wait for the promote flag, then run `activate` once. Returns True when it promoted. A failure in `activate` is logged, recorded in STATE.failed and re-raised (the slot manager sees it in the state route and rolls back)."""
    path = flag or promote_flag_path()
    while not STATE.promoted:
        if os.path.exists(path):
            STATE.standby = False
            STATE.promoted = True
            STATE.promoted_at = time.time()
            logger.info("[fe-standby] promote flag %s seen: starting the work a normal boot starts", path)
            try:
                await activate()
            except Exception as exc:  # the slot manager reads `failed` from the state route and rolls back
                STATE.failed = f"{type(exc).__name__}: {exc}"[:200]
                logger.exception("[fe-standby] start-up work failed")
                raise
            STATE.activated = True
            return True
        await asyncio.sleep(poll_s)
    return False
