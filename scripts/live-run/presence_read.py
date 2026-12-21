#!/usr/bin/env python3
"""ORW-1288 (TC-2.11): the removal gate's numbers from ONE run's front-end log (the pass bar's check, Overseer A 12-20). Standard library only; counts, never log text.

  - presence-wall: the share of checked replies whose `[one-check] ... rules=` line names presence-wall (the bar is under 5%), and how many of those ended on the plain line
    (`result=plain`: the player was shown the correction line, not a reply; the bar is 0 shown).
  - movers: the `[presence-mover] mover=<kind>` lines (one per committed houseguest move the web tier made: plan-move, companion-seat, ops-regroup), by kind.

    python3 scripts/live-run/presence_read.py <fe.log>      prints the JSON read
"""
from __future__ import annotations

import json
import re
import sys

PRESENCE_WALL_MAX = 0.05
MIN_CHECKED = 40   # the card's 40-turn season: a rate over fewer checked replies is reported, not judged
ONE_CHECK_RX = re.compile(r"\[one-check\] findings=(\d+) rules=(\S+) rewrite=(\d+) result=(\S+)")
MOVER_RX = re.compile(r"\[presence-mover\] mover=([a-z-]+) n=\d+")


def read(path: str) -> dict:
    checked = pw = pw_plain = 0
    movers: dict = {}
    with open(path, "r", errors="replace") as f:
        for line in f:
            if "[one-check]" in line:
                m = ONE_CHECK_RX.search(line)
                if m:
                    checked += 1
                    if "presence-wall" in m.group(2).split(","):
                        pw += 1
                        pw_plain += m.group(4) == "plain"
            elif "[presence-mover]" in line:
                m = MOVER_RX.search(line)
                if m:
                    movers[m.group(1)] = movers.get(m.group(1), 0) + 1
    rate = pw / checked if checked else None
    return {"checked": checked, "presenceWall": pw, "presenceWallShown": pw_plain, "rate": rate, "movers": dict(sorted(movers.items())),
            "judged": checked >= MIN_CHECKED, "pass": (rate < PRESENCE_WALL_MAX and pw_plain == 0) if checked >= MIN_CHECKED else None}


def line(r: dict) -> str:
    """One report line: the rate, the shown count and the movers, in words."""
    pct = "-" if r["rate"] is None else "%.1f%%" % (100 * r["rate"])
    mv = ", ".join("%s %d" % kv for kv in r["movers"].items()) or "none"
    tail = "" if r["judged"] else " (under %d checked replies: reported, not judged)" % MIN_CHECKED
    return "presence-wall in %d of %d checked replies (%s; bar < 5%%), %d of them shown as the plain line (bar 0); movers: %s%s" % (r["presenceWall"], r["checked"], pct, r["presenceWallShown"], mv, tail)


if __name__ == "__main__":
    print(json.dumps(read(sys.argv[1]), indent=1))
