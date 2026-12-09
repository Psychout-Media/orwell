#!/usr/bin/env python3
"""ORW-1054: the nightly hold report. READ-ONLY; AGGREGATES ONLY; held messages are printed, not bounded (ORW-947: talking while an event is not due is play); a repeated player line is flagged.

Prints ONE JSON object:
  * per phase: how many hold runs the journal shows, and the largest held-message count a run reached ("production holds <phase> ... not due yet (message n/N)");
  * the longest run of identical consecutive player messages in any session, how many runs reach FLAG_RUN (5) or more, and a `flag` boolean.
It never prints a message, a name or an id: a phase name and numbers only. It opens app.db read-only and reads the journal text file given.

  python3 frontend/scripts/hold_report.py --log data/fe.log --db data/app.db [--flag-run 5]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys

_REFUSED_NAMES = {"settings.json", ".env", "secrets.json", "credentials.json"}
_HOLD = re.compile(r"production holds (?P<phase>[A-Za-z0-9_-]+) for user=(?P<user>\S+) - not due yet \(message (?P<n>\d+)/(?P<cap>\d+)\)")
FLAG_RUN = 5


def _guard_path(p: str) -> str:
    base = os.path.basename(p or "")
    if base.lower() in _REFUSED_NAMES or base.lower().endswith((".key", ".pem")):
        raise SystemExit(f"refused: {base} is a settings or key file; this report never reads those")
    return p


def hold_runs(lines) -> dict:
    """phase -> {"runs": n, "max_held": n}. A run is one (user, phase) series whose counter keeps rising; a counter that falls or restarts begins a new run."""
    last: dict = {}
    out: dict = {}
    for line in lines:
        m = _HOLD.search(line)
        if not m:
            continue
        key, n, phase = (m["user"], m["phase"]), int(m["n"]), m["phase"]
        slot = out.setdefault(phase, {"runs": 0, "max_held": 0})
        if key not in last or n <= last[key]:
            slot["runs"] += 1
        last[key] = n
        slot["max_held"] = max(slot["max_held"], n)
    return out


def identical_runs(messages_by_session: dict) -> list:
    """The length of every run of identical consecutive player messages (whitespace and case ignored), runs of 2 or more only."""
    runs = []
    for msgs in messages_by_session.values():
        prev, n = None, 0
        for t in msgs:
            k = " ".join((t or "").split()).lower()
            if k and k == prev:
                n += 1
            else:
                if n >= 2:
                    runs.append(n)
                prev, n = k, 1
        if n >= 2:
            runs.append(n)
    return runs


def _player_messages(db_path: str, since_hours: float | None = None) -> dict:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        where, args = "role = 'user'", []
        if since_hours:
            where, args = where + " AND timestamp >= datetime('now', ?)", [f"-{float(since_hours)} hours"]
        rows = con.execute(f"SELECT session_id, content FROM chat_messages WHERE {where} ORDER BY session_id, COALESCE(seq, 0), timestamp", args).fetchall()
    finally:
        con.close()
    out: dict = {}
    for sid, content in rows:
        out.setdefault(sid, []).append(content if isinstance(content, str) else "")
    return out


def report(lines, messages_by_session: dict, flag_run: int = FLAG_RUN) -> dict:
    runs = identical_runs(messages_by_session)
    return {
        "phases": hold_runs(lines),
        "longest_identical_player_run": max(runs, default=0),
        "identical_runs_at_or_over_flag": sum(1 for r in runs if r >= flag_run),
        "flag_run": flag_run,
        "flag": any(r >= flag_run for r in runs),
    }


def plain_line(out: dict) -> str:
    """FLAG or OK, then the numbers. The bound (ORW-947): any number of messages may pass while an event is not due; the player repeating one line FLAG_RUN times in a row is the stuck sign."""
    held = ", ".join(f"{p} {v['max_held']}" for p, v in sorted(out["phases"].items())) or "none"
    return (f"{'FLAG' if out['flag'] else 'OK'} longest run of one repeated player line {out['longest_identical_player_run']} (flag at {out['flag_run']}); "
            f"most messages held before an event, by phase: {held}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--log", required=True)
    ap.add_argument("--db", required=True)
    ap.add_argument("--flag-run", type=int, default=FLAG_RUN)
    ap.add_argument("--since-hours", type=float, default=None, help="only player messages this recent (default: all)")
    ap.add_argument("--line", action="store_true", help="one plain line instead of JSON (the doctor)")
    a = ap.parse_args(argv)
    with open(_guard_path(a.log), encoding="utf-8", errors="replace") as fh:
        lines = fh.readlines()
    out = report(lines, _player_messages(_guard_path(a.db), a.since_hours), a.flag_run)
    print(plain_line(out) if a.line else json.dumps(out, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
