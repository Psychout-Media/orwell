#!/usr/bin/env python3
"""ORW-1248 (turn-contract step 3): prepare and run, in rig order, the played-season GATE measurements that release the removal branches, then print one table.

Rig order (each is one played season through l3_season.sh, same slot, lock and stop rules):
  1. shadow season: main with overseer_mode=shadow and game_shadow_extractors on   -> ORW-1299 (five extractors) and ORW-1310
  2. dev gate season: the dev defaults written explicitly and read back at both ends -> ORW-1306 (TC-0.12 and TC-0.16)

    python3 scripts/live-run/gate_runs.py [--slot 1|2] [--season shadow|stitch|all]      play the season(s) and print the gate table
    python3 scripts/live-run/gate_runs.py --read-only FE_DATA_DIR [--session ID] --season shadow|stitch   re-read a finished run's ledger
    python3 scripts/live-run/gate_runs.py --dry-run [--fixture REPORT.json]              validate arguments, print the plan, parse a fixture report; no rig

ORW-1310 also reads overseer_mode back from the run's settings at the start (the dials l3_season.sh wrote, kept in the run dir) and at the end of the season; PASS needs shadow at both.
The gate numbers come from the accuracy report (frontend/src/orwell_accuracy_report.py: shadowMiss, overseerWouldPull, sentencesCut, redoTurns). Only non-secret dev dials are
written, through l3_season.sh's L3_SETTINGS merge into the rig's frontend/data/settings.json; data/.env and keys are never read or written.
Exit 0 when every gate asked for PASSes, 1 when any FAILs, 2 when something could not be measured or run.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.environ.get("ORWELL_KIT") or os.path.join(HERE, "..", "rehearsal-kit")
ACC_PATH = os.path.join(HERE, "..", "..", "frontend", "src", "orwell_accuracy_report.py")

MIN_READ_TURNS = 100       # a 1% rate reads nothing under about 100 read turns (same floor as l3_read.py, ORW-1299)
SHADOW_MAX = 0.01          # ORW-1299: miss rate under 1% per extractor (SHADOW_MAX_RATE in the accuracy report)
REDO_MAX = 0.05            # ORW-1306 TC-0.16: replies written twice under 5% (REDO_MAX_RATE in the accuracy report)
BR = "overseer-a/"

# The dev defaults of the two dials season 1 turns (frontend/src/settings.py): season 2 writes them back explicitly, so it never inherits season 1's shadow settings.
DEV_DEFAULTS = {"overseer_mode": "active", "game_shadow_extractors": None}  # None = follow the deployment (on when not production)

# Season profiles, in rig order: the non-secret settings each writes (the settings the repo already uses: overseer_mode, game_shadow_extractors).
SEASONS = {
    "shadow": {"settings": {"overseer_mode": "shadow", "game_shadow_extractors": True}},
    "stitch": {"settings": DEV_DEFAULTS},
}
ORDER = ("shadow", "stitch")

# The ORW-1299 extractors: the name each counts under in `shadowMiss` (shadow_extract.WRITES / claim_commit), and the branch it releases.
EXTRACTORS = (
    ("alliance", "auto-alliance", BR + "orw1299-remove-alliance"),
    ("confide", "auto-confide", BR + "orw1299-remove-confide"),
    ("expose", "auto-expose-secret", BR + "orw1299-remove-expose"),
    ("trade", "auto-trade-secret", BR + "orw1299-remove-trade"),
    ("claimcommit", "claim-commit:", BR + "orw1299-remove-claimcommit"),  # one entry per tool: the prefix; the worst one is the figure
)


def load_acc():
    spec = importlib.util.spec_from_file_location("orwell_accuracy_report", ACC_PATH)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def _pct(x) -> str:
    return "n/a" if x is None else "%.2f%%" % (x * 100)


def _row(card: str, gate: str, status: str, value: str, bar: str, branch: str) -> dict:
    return {"card": card, "gate": gate, "status": status, "value": value, "threshold": bar, "releases": branch}


def overseer_reads_problem(start, end) -> str | None:
    """ORW-1310: why the shadow overseer cannot be vouched for (None when `overseer_mode` read back as shadow at BOTH the start and the end of the season).
    The ledger records no overseer mode, so the run's own settings are the only source."""
    for label, v in (("start", start), ("end", end)):
        if v is None:
            return "overseer_mode missing at the %s of the season" % label
        if v != "shadow":
            return "overseer_mode was %r at the %s of the season (not shadow)" % (v, label)
    return None


def read_mode(path: str):
    """`overseer_mode` from a settings JSON file; None when the file or the key is missing or unreadable."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            v = json.load(f).get("overseer_mode")
        return v if isinstance(v, str) else None
    except (OSError, ValueError, AttributeError):
        return None


def read_dials(path: str):
    """The two gate dials (overseer_mode, game_shadow_extractors) from a settings JSON file; None when the file is missing or unreadable."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        return {k: d.get(k) for k in DEV_DEFAULTS} if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def dials_problem(expected: dict, start, end) -> str | None:
    """ORW-1306: why season 2 cannot be vouched for as a dev-defaults season (None when both reads equal `expected`)."""
    for label, d in (("start", start), ("end", end)):
        if d is None:
            return "dials missing at the %s of the season" % label
        bad = sorted(k for k in expected if d.get(k) != expected[k])
        if bad:
            return "%s was %s at the %s of the season (dev default %s)" % (bad[0], json.dumps(d.get(bad[0])), label, json.dumps(expected[bad[0]]))
    return None


def gates_for(season: str, r: dict, mode_reads: tuple = ("shadow", "shadow"), dev_problem: str | None = None) -> list[dict]:
    """The gate rows one season's accuracy report decides. status is PASS, FAIL or NOT-MEASURED (never a pass when the data cannot say).
    `mode_reads` = (overseer_mode at start, at end) of the shadow season; ORW-1310 is PASS only when both are shadow and nothing was left unhandled."""
    out: list[dict] = []
    if season == "shadow":
        st = r.get("shadowTurns") or 0
        miss = r.get("shadowMiss") or {}
        for label, key, branch in EXTRACTORS:
            bar = "< 1%% of >= %d read turns" % MIN_READ_TURNS
            if st < MIN_READ_TURNS:
                out.append(_row("ORW-1299", "shadow miss: " + label, "NOT-MEASURED", "%d read turns" % st, bar, branch))
                continue
            hits = [(n, v) for n, v in sorted(miss.items()) if (n.startswith(key) if key.endswith(":") else n == key)]
            worst = max((v.get("rate") or 0.0 for _, v in hits), default=0.0)  # an extractor with no would-commit counter missed on no turn
            turns = max((v.get("turns") or 0 for _, v in hits), default=0)
            out.append(_row("ORW-1299", "shadow miss: " + label, "PASS" if worst < SHADOW_MAX else "FAIL", "%s (%d of %d turns)" % (_pct(worst), turns, st), bar, branch))
        ow = {k: v for k, v in (r.get("overseerWouldPull") or {}).items() if v}
        gate, b = "unhandled levers (overseer-would:*)", BR + "orw1310-remove-overseer"
        why = overseer_reads_problem(*mode_reads)
        if why:
            out.append(_row("ORW-1310", gate, "NOT-MEASURED", why, "0", b))
        elif not (r.get("turns") or 0):
            out.append(_row("ORW-1310", gate, "NOT-MEASURED", "no turns", "0", b))
        else:
            out.append(_row("ORW-1310", gate, "FAIL" if ow else "PASS",
                            "%d (%s)" % (sum(ow.values()), ", ".join("%s %d" % kv for kv in sorted(ow.items()))) if ow else "0", "0", b))
    else:
        n, cut, rt = r.get("turns") or 0, r.get("sentencesCut") or 0, r.get("redoTurns") or 0
        b = BR + "orw1306-remove-stitching"
        if dev_problem:
            out.append(_row("ORW-1306", "TC-0.12 sentences cut", "NOT-MEASURED", dev_problem, "0", b))
            out.append(_row("ORW-1306", "TC-0.16 replies written twice", "NOT-MEASURED", dev_problem, "< 5%", b))
        elif not n:
            out.append(_row("ORW-1306", "TC-0.12 sentences cut", "NOT-MEASURED", "no turns", "0", b))
            out.append(_row("ORW-1306", "TC-0.16 replies written twice", "NOT-MEASURED", "no turns", "< 5%", b))
        else:
            out.append(_row("ORW-1306", "TC-0.12 sentences cut", "PASS" if cut == 0 else "FAIL", str(cut), "0", b))
            out.append(_row("ORW-1306", "TC-0.16 replies written twice", "PASS" if rt / n < REDO_MAX else "FAIL", "%s (%d of %d turns)" % (_pct(rt / n), rt, n), "< 5%", b))  # the unrounded share
    return out


def render(rows: list[dict]) -> str:
    cols = ("card", "gate", "value", "threshold", "status", "releases")
    heads = ("Card", "Gate", "Measured", "Threshold", "Result", "Releases branch")
    w = [max([len(h)] + [len(str(r[c])) for r in rows]) for c, h in zip(cols, heads)]

    def line(vals):
        return "  ".join(str(v).ljust(x) for v, x in zip(vals, w)).rstrip()
    return "\n".join([line(heads), line(["-" * x for x in w])] + [line([r[c] for c in cols]) for r in rows])


def report_from_fixture(path: str) -> dict:
    """A saved accuracy report: either one report dict, or the `--json` list `[{user, season, report}]` (the last entry is read)."""
    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)
    if isinstance(d, list):
        d = d[-1].get("report") if d and isinstance(d[-1], dict) else None
    if not isinstance(d, dict) or "turns" not in d:
        raise ValueError("fixture is not an accuracy report (no `turns`)")
    return d


def report_from_fe_data(fe_data: str, session: str | None) -> dict:
    """The accuracy report of the newest season in the ledger under a front-end data dir (or of `session`)."""
    acc = load_acc()
    lp = os.path.join(fe_data, "orwell_sync_ledger.json")
    if not os.path.exists(lp):
        raise ValueError("no ledger at %s" % lp)
    with open(lp, "r", encoding="utf-8") as f:
        data = json.load(f)
    ttfw = os.path.join(fe_data, "ttfw.jsonl")
    reports = acc.reports_all(data, ttfw if os.path.exists(ttfw) else None)
    if session:
        reports = [x for x in reports if x[1] == session]
    if not reports:
        raise ValueError("the ledger holds no season to read")
    last: dict = {}
    for bucket in data.values():
        for e in bucket if isinstance(bucket, list) else []:
            if isinstance(e, dict):
                ts = e.get("ts") if isinstance(e.get("ts"), (int, float)) else 0
                s = str(e.get("session") or "")
                last[s] = max(last.get(s, 0), ts)
    return max(reports, key=lambda x: last.get(x[1], 0))[2]


def rig_fe_data(slot: str) -> str:
    """The slot's front-end data dir, resolved by the kit's own slot.sh (never guessed)."""
    out = subprocess.run(["bash", "-c", '. "$1/slot.sh" && printf "%s" "$WT"', "_", KIT], env={**os.environ, "RIG_SLOT": slot},
                         capture_output=True, text=True, check=True).stdout
    return os.path.join(out, "frontend", "data")


def rig_paths(slot: str) -> tuple[str, str]:
    """(the slot's settings.json, its run dir), resolved by the kit's own slot.sh."""
    out = subprocess.run(["bash", "-c", '. "$1/slot.sh" && printf "%s\\n%s" "$WT" "$RIG_RUN_PTR"', "_", KIT], env={**os.environ, "RIG_SLOT": slot},
                         capture_output=True, text=True, check=True).stdout.split("\n")
    run = ""
    try:
        run = open(out[1], "r", encoding="utf-8").read().strip()
    except OSError:
        pass
    return os.path.join(out[0], "frontend", "data", "settings.json"), run


def play(season: str, slot: str) -> int:
    env = {**os.environ, "RIG_SLOT": slot, "L3_SETTINGS": json.dumps(SEASONS[season]["settings"])}
    return subprocess.run(["bash", os.path.join(HERE, "l3_season.sh")], env=env).returncode


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--slot", choices=("1", "2"), default=os.environ.get("RIG_SLOT", "1"), help="the rig slot (RIG_SLOT; default 1)")
    ap.add_argument("--season", choices=("shadow", "stitch", "all"), default="all")
    ap.add_argument("--read-only", metavar="FE_DATA", help="skip playing: read the ledger under this front-end data dir (one season profile at a time)")
    ap.add_argument("--session", help="read this ledger session instead of the newest")
    ap.add_argument("--dry-run", action="store_true", help="validate the arguments and print the plan; with --fixture parse a saved accuracy report. No rig, no model.")
    ap.add_argument("--fixture", metavar="REPORT.json", help="with --dry-run: an accuracy report (or its --json list) to compute the gate table from")
    ap.add_argument("--json", action="store_true", help="print the rows as JSON")
    a = ap.parse_args(argv)
    seasons = list(ORDER) if a.season == "all" else [a.season]
    if a.read_only and len(seasons) != 1:
        ap.error("--read-only reads one season profile: add --season shadow or --season stitch")
    if a.fixture and not a.dry_run:
        ap.error("--fixture needs --dry-run")
    if a.dry_run:
        print("DRY RUN (no rig, no model). Slot %s. Plan, in rig order:" % a.slot)
        for i, s in enumerate(seasons):
            print("  season %d: %s (settings written: %s)" % (i + 1, s, json.dumps(SEASONS[s]["settings"])))
        if not a.fixture:
            return 0
        try:
            r = report_from_fixture(a.fixture)
        except (OSError, ValueError) as e:
            print("fixture unreadable: %s" % e, file=sys.stderr)
            return 2
        rows = [g for s in seasons for g in gates_for(s, r, ("shadow", "shadow"))]  # a fixture has no settings to read back: both reads assumed shadow
    else:
        rows = []
        for s in seasons:
            reads = (None, None)  # overseer_mode (start, end): a read-only re-read has no start read, so ORW-1310 is NOT-MEASURED there
            dials = (None, None)  # both gate dials (start, end): the same for ORW-1306, whose season must run on the dev defaults
            if a.read_only:
                fe_data = a.read_only
                reads = (None, read_mode(os.path.join(fe_data, "settings.json")))
                dials = (None, read_dials(os.path.join(fe_data, "settings.json")))
            else:
                rc = play(s, a.slot)
                if rc > 1:
                    print("season %s could not run (l3_season.sh exit %d)" % (s, rc), file=sys.stderr)
                    rows += gates_for(s, {}, (None, None), "season did not run")
                    continue
                fe_data = rig_fe_data(a.slot)
                settings, run = rig_paths(a.slot)
                reads = (read_mode(os.path.join(run, "gate-settings-start.json")) if run else None, read_mode(settings))
                dials = (read_dials(os.path.join(run, "gate-settings-start.json")) if run else None, read_dials(settings))
            dev = dials_problem(DEV_DEFAULTS, *dials) if s == "stitch" else None
            try:
                rows += gates_for(s, report_from_fe_data(fe_data, a.session), reads, dev)
            except (OSError, ValueError) as e:
                print("season %s: %s" % (s, e), file=sys.stderr)
                rows += gates_for(s, {}, (None, None), "no report")
    print(json.dumps(rows, indent=1) if a.json else render(rows))
    if any(r["status"] == "FAIL" for r in rows):
        return 1
    return 2 if any(r["status"] == "NOT-MEASURED" for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
