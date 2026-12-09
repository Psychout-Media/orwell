#!/usr/bin/env python3
"""Post-playtest readout: aggregates only, read-only. Feeds ORW-1271 to ORW-1273, ORW-1299, ORW-1309 and ORW-1536.

Reads the turn ledger (``orwell_sync_ledger.json``) and the timing file (``ttfw.jsonl``) in the app's data folder, and optionally the service journal.
It writes nothing, opens no database and makes no call. It prints counts, rates, times, rule names and error class names: never a player, a session,
a houseguest or any text of a message. The season numbers come from the one report implementation (``orwell_accuracy_report``).

    journalctl -u orwell-frontend --since "..." -o cat | python3 -I tools/playtest_readout.py --since 2026-12-08T23:00Z --journal -
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

LEDGER_CAP = 200  # rows the ledger keeps per player
_ONE_CHECK = re.compile(r"\[one-check\] findings=\d+ rules=\S+ rewrite=(\d+) result=([a-z-]+) check_ms=(\d+) rewrite_ms=(\d+)")
_READING = re.compile(r"\[reading\] outcome=([A-Za-z:_-]+) kinds=.*? ms=(\d+)")


def when(text: str) -> float:
    """Epoch seconds from epoch seconds or an ISO time (``Z`` allowed; a time with no zone is UTC)."""
    try:
        return float(text)
    except ValueError:
        d = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


def _report_module(app_dir: str):
    path = os.path.join(app_dir, "frontend", "src", "orwell_accuracy_report.py")
    spec = importlib.util.spec_from_file_location("_readout_accuracy", path)
    mod = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True  # read-only: leave nothing in the app's folder
    spec.loader.exec_module(mod)
    return mod


def pct(values: list, q: float):
    v = sorted(values)
    return int(v[min(len(v) - 1, int(len(v) * q))]) if v else None


def spread(values: list) -> dict:
    return {"n": len(values), "p50": pct(values, 0.5), "p95": pct(values, 0.95)}


def ledger_rows(path: str, since: float, until: float) -> tuple:
    """(rows of every player inside the window, how many players' kept rows may not reach back to the window's start)."""
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    rows, short = [], 0
    for bucket in data.values() if isinstance(data, dict) else ():
        mine = [e for e in bucket if isinstance(e, dict) and isinstance(e.get("ts"), (int, float))] if isinstance(bucket, list) else []
        inside = [e for e in mine if since <= e["ts"] / 1000.0 <= until]
        rows += inside
        short += bool(inside and len(mine) >= LEDGER_CAP and min(e["ts"] for e in mine) / 1000.0 > since)
    return rows, short


def counter_totals(rows: list) -> dict:
    out: dict = {}
    for e in rows:
        for k, v in (e.get("counters") if isinstance(e.get("counters"), dict) else {}).items():
            if isinstance(v, int) and not isinstance(v, bool) and v >= 0 and not str(k).startswith(("move-day:", "reading-ms")):
                out[str(k)] = out.get(str(k), 0) + v
    return out


def latency(path: str, since: float, until: float) -> dict:
    first, whole = [], []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    e = json.loads(line)
                    if not since <= float(e["ts"]) <= until:
                        continue
                except (ValueError, KeyError, TypeError):
                    continue
                for field, into in (("ttfw_ms", first), ("whole_ms", whole)):
                    if isinstance(e.get(field), (int, float)):
                        into.append(e[field])
    except OSError:
        return {"error": "no timing file"}
    return {"firstWordMs": spread(first), "wholeReplyMs": spread(whole)}


#: ORW-1021: the guards' own warning lines; each is one reply a closed-set guard held or cut.
_GUARD_LINES = {"preEmissionHeld": "pre-emission guard HELD", "sceneBreakerHeld": "scene circuit-breaker HELD", "roleClaimStripped": "role-claim guard STRIPPED"}


def journal(lines) -> dict:
    results: dict = {}
    check_ms, rewrite_ms, reading_ms = [], [], []
    outcomes: dict = {}
    held = {name: 0 for name in _GUARD_LINES}
    for line in lines:
        for name, mark in _GUARD_LINES.items():
            if mark in line:
                held[name] += 1
        m = _ONE_CHECK.search(line)
        if m:
            results[m.group(2)] = results.get(m.group(2), 0) + 1
            check_ms.append(int(m.group(3)))
            if int(m.group(1)):
                rewrite_ms.append(int(m.group(4)))
        m = _READING.search(line)
        if m:
            outcomes[m.group(1)] = outcomes.get(m.group(1), 0) + 1
            reading_ms.append(int(m.group(2)))
    return {"guardsFired (ORW-1021)": held, "oneCheck": {"results": results, "checkMs": spread(check_ms), "rewriteMs": spread(rewrite_ms)},
            "reading": {"outcomes": outcomes, "ms": spread(reading_ms)}}


def readout(data_dir: str, app_dir: str, since: float, until: float, journal_lines=None) -> dict:
    rows, short = ledger_rows(os.path.join(data_dir, "orwell_sync_ledger.json"), since, until)
    r = _report_module(app_dir).report_from_rows(rows)
    c = counter_totals(rows)

    def pick(*keys):
        return {k: r.get(k) for k in keys}

    def under(prefix):
        return {k[len(prefix):]: v for k, v in sorted(c.items()) if k.startswith(prefix)}

    out = {
        "window": {"since": datetime.fromtimestamp(since, timezone.utc).isoformat(), "until": datetime.fromtimestamp(until, timezone.utc).isoformat()},
        "turns": r["turns"], "unreadableRows": r["unreadableRows"], "playersWhoseOldestRowsMayBeGone": short,
        "reading": {**pick("readingCalls", "readingFallbacks", "readingFallbackRate", "readingP95Ms"),
                    "turnsRead": c.get("reading-turns-read", 0), "missedByOldExtractor (ORW-1299)": under("reading-missed:")},
        "contradictions (ORW-1270)": pick("repliesChecked", "contradictionsShown"),
        "cuts (ORW-1271)": pick("sentencesCut", "repliesWithCuts", "cutsByGuard"),
        "outOfSync (ORW-1272)": pick("desyncTurns", "fallbackLineTurns", "redoTurns", "redoRate"),
        "voiced (ORW-1273)": pick("voicedRate", "voicedGoal", "voicedEventsHanded", "exitsHanded", "exitsUnvoiced", "arrivalsHanded", "arrivalsUnvoiced", "offersOpened", "offersVoiced", "offersUnvoiced"),
        "oneCheck": pick("oneCheckFoundByRule", "oneCheckCountedByRule", "oneCheckTurnsWithResults", "oneCheckPauseTurns"),
        "judges": {name: {"turns": c.get(f"{name}-turns", 0), "timeouts": c.get(f"{name}-timeout", 0), "errors": c.get(f"{name}-error", 0)} for name in ("fact-judge", "canon-judge")},
        "latency (ORW-1536)": latency(os.path.join(data_dir, "ttfw.jsonl"), since, until),
    }
    def share(part, whole):
        return round(part / whole, 3) if whole else "not measured"

    canon_ok, canon_no = c.get("canon-recorded", 0), c.get("canon-refused", 0)
    model_scenes, asked, belt = c.get("scene-record:model", 0), c.get("scene-record:asked", 0), c.get("scene-record:recorded", 0)
    # How often a record that was TRIED was kept. Not the share of facts the story introduced: nothing lists those yet (ORW-1274).
    out["newFactRecording (ORW-1274)"] = {
        "roomDetails (ORW-1311, class b)": {"recorded": canon_ok, "refused": canon_no, "shareKept": share(canon_ok, canon_ok + canon_no)},
        "socialScenes (ORW-1314, class e)": {"recordedByStoryteller": model_scenes, "backstopAsked": asked, "backstopRecorded": belt, "shareKept": share(model_scenes + belt, model_scenes + asked)},
    }
    if journal_lines is not None:
        out["fromJournal"] = journal(journal_lines)
        held = out["fromJournal"]["guardsFired (ORW-1021)"]
        out["heldPerTurn (ORW-1021, alert above 0.02)"] = share(sum(held.values()), out["turns"])
    return out


def main(argv: list) -> int:
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--app-dir", default=here, help="the installed app's folder (the one holding frontend/)")
    p.add_argument("--data-dir", default=None, help="the front end's data folder; default <app-dir>/frontend/data")
    p.add_argument("--since", default=None, help="ISO time or epoch seconds; default 12 hours ago")
    p.add_argument("--until", default=None)
    p.add_argument("--journal", default=None, help="a file of the service journal, or - for standard input")
    a = p.parse_args(argv)
    until = when(a.until) if a.until else time.time()
    since = when(a.since) if a.since else until - 12 * 3600
    data_dir = a.data_dir or os.path.join(a.app_dir, "frontend", "data")
    lines = None
    if a.journal:
        lines = sys.stdin if a.journal == "-" else open(a.journal, "r", encoding="utf-8", errors="replace")
    try:
        print(json.dumps(readout(data_dir, a.app_dir, since, until, lines), indent=1))
    except (OSError, ValueError) as e:
        print(f"readout unavailable: {type(e).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
