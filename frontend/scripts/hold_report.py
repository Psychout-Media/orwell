#!/usr/bin/env python3
"""ORW-1054: the nightly hold report. READ-ONLY; AGGREGATES ONLY. Talking while an event is not due is play (ORW-947) and is never cut short here; the report only
flags. Two signs that something is stuck: a phase held for more than HOLD_BOUND player messages (the premiere: PHASE_BOUNDS), and one player line repeated FLAG_RUN times in a row.

Prints ONE JSON object:
  * per phase: how many hold runs the journal shows, and the largest held-message count a run reached ("production holds <phase> ... not due yet (message n/N)");
  * `bound` and `over_bound`: the phases whose largest run went past HOLD_BOUND (the premiere: PHASE_BOUNDS);
  * the longest run of identical consecutive player messages in any session, how many runs reach FLAG_RUN (5) or more;
  * `flag`: true when either sign shows.
It never prints a message, a name or an id: a phase name and numbers only. It opens app.db read-only and reads the journal text file given.
`--fail` exits 1 when `flag` is true (for a scheduled run); without it the exit is 0 and the doctor reads the FLAG/OK word.

  python3 frontend/scripts/hold_report.py --log data/fe.log --db data/app.db [--flag-run 5] [--bound 60] [--fail]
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
# ORW-1054 (Coordinator 12-19: a pacing call, set from the hold data): the most player messages one phase may be held "not due yet" before the report flags it.
# Measured on real play (dev, 11-19 to 11-25, 43 hold runs, before #3391's one-call wait): median 20, largest 50 (by phase the largest were 23 to 50); after ORW-837
# median 13, largest 45. The premiere's planned social window is 48 messages (_PREMIERE_SOCIAL_MESSAGES). 60 sits above every run measured and above that window, and
# well under the 150-message safety release in routes/chat_helpers.py (_PRODUCTION_HOLD_CAP), which is what actually frees a stuck clock; this number never holds or
# releases anything. At the engine's 5 in-game minutes a message, 60 is five in-game hours of talk with the event still not due.
HOLD_BOUND = 60
# The premiere runs longer by design: the whole move-in night is one held phase (arrivals, the toast, the bed rush), and a player who only talks (never hangs out)
# legitimately sends far more than 60 there. Stub-stack runs of exactly that player (the ORW-1081 talk-only smoke and its siblings, 203 premiere runs, 12-08 to 12-19):
# median 24, p90 91. 120 sits above that p90 and under the 150 release. Every other phase uses HOLD_BOUND.
PHASE_BOUNDS = {"premiere": 120}


def bound_for(phase: str, bound: int = HOLD_BOUND) -> int:
    """The flag line for one phase: the premiere's own when the default bound is in use, else the bound given (a --bound override applies to every phase)."""
    return PHASE_BOUNDS.get(phase, bound) if bound == HOLD_BOUND else bound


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


def report(lines, messages_by_session: dict, flag_run: int = FLAG_RUN, bound: int = HOLD_BOUND) -> dict:
    runs = identical_runs(messages_by_session)
    phases = hold_runs(lines)
    over = sorted(p for p, v in phases.items() if v["max_held"] > bound_for(p, bound))
    return {
        "phases": phases,
        "bound": bound,
        "phase_bounds": {p: bound_for(p, bound) for p in sorted(phases) if bound_for(p, bound) != bound},
        "over_bound": over,
        "longest_identical_player_run": max(runs, default=0),
        "identical_runs_at_or_over_flag": sum(1 for r in runs if r >= flag_run),
        "flag_run": flag_run,
        "flag": bool(over) or any(r >= flag_run for r in runs),
    }


def plain_line(out: dict) -> str:
    """FLAG or OK, then the numbers: the longest repeated player line (flag at FLAG_RUN) and the most messages held per phase (flag past HOLD_BOUND)."""
    held = ", ".join(f"{p} {v['max_held']}" for p, v in sorted(out["phases"].items())) or "none"
    over = f"; held past the bound: {', '.join(out['over_bound'])}" if out.get("over_bound") else ""
    extra = "".join(f", {p} {b}" for p, b in sorted((out.get("phase_bounds") or {}).items()))
    return (f"{'FLAG' if out['flag'] else 'OK'} longest run of one repeated player line {out['longest_identical_player_run']} (flag at {out['flag_run']}); "
            f"most messages held before an event, by phase: {held} (flag past {out['bound']}{extra}){over}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--log", required=True)
    ap.add_argument("--db", required=True)
    ap.add_argument("--flag-run", type=int, default=FLAG_RUN)
    ap.add_argument("--bound", type=int, default=HOLD_BOUND, help="flag a phase held for more player messages than this")
    ap.add_argument("--fail", action="store_true", help="exit 1 when the report flags (for a scheduled run)")
    ap.add_argument("--since-hours", type=float, default=None, help="only player messages this recent (default: all)")
    ap.add_argument("--line", action="store_true", help="one plain line instead of JSON (the doctor)")
    a = ap.parse_args(argv)
    with open(_guard_path(a.log), encoding="utf-8", errors="replace") as fh:
        lines = fh.readlines()
    out = report(lines, _player_messages(_guard_path(a.db), a.since_hours), a.flag_run, a.bound)
    print(plain_line(out) if a.line else json.dumps(out, sort_keys=True))
    return 1 if a.fail and out["flag"] else 0


if __name__ == "__main__":
    sys.exit(main())
