"""ORW-1543: a triggered ops run says it started, and says so when a restart cut it off, so an old result is never read as the new one."""
from __future__ import annotations

import json
import os
import time


def _write(ops_dir: str, result_name: str, ev: dict) -> None:
    tmp = os.path.join(ops_dir, result_name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(ev, fh, indent=1)
        os.replace(tmp, os.path.join(ops_dir, result_name))
    except OSError:  # failsoft-ok: the run itself goes on and writes its result at the end
        pass


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def started(ops_dir: str, result_name: str) -> None:
    """Replace the last result as soon as a run begins (no `finishedAt` until it ends)."""
    _write(ops_dir, result_name, {"status": "running", "startedAt": _now()})


def mark_interrupted(ops_dir: str, result_name: str) -> None:
    """At startup: a result still saying `running` belongs to a process that is gone."""
    try:
        with open(os.path.join(ops_dir, result_name), encoding="utf-8") as fh:
            ev = json.load(fh)
    except (OSError, ValueError):
        return
    if isinstance(ev, dict) and ev.get("status") == "running":
        _write(ops_dir, result_name, {**ev, "status": "interrupted", "error": "interrupted", "finishedAt": _now()})
