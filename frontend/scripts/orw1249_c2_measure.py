#!/usr/bin/env python3
"""ORW-1249 C.2: measure the one check against labelled sentence sets (ORW-1382's held-out sets).

Each set is {boards, sentences}. A board is a plain record of the game's state (phase, hoh, nominees, veto_holder, veto_used,
evicted, houseguests, ...); a sentence has id, board, text and label ("must_catch" or "keep"). For every sentence the harness
builds the check's one snapshot from its board, sets the turn's starting board to the same board (a quiet turn; since ORW-1525 the
go-live rules judge it exactly as with no starting board), runs every registered rule through `one_check.run_check`, and counts the
sentence as flagged when any rule reports it, in count or finding mode.

It reports, per set and overall: recall (must_catch rows flagged / must_catch rows), false positives (keep rows flagged / keep
rows), precision, and the same split by rule. No model call, no engine, no network: the snapshot reader is the board.

By default it prints aggregates only. `--ids` adds the ids (never the text) of the missed must_catch rows and the flagged keep
rows, for working on a rule; do not use `--ids` on a sealed set you are measuring blind.

    python3 scripts/orw1249_c2_measure.py [SET.json ...] [--json] [--ids]

With no paths it reads the two ORW-1382 fixtures at tests/support_orw1382_held_out.json and tests/support_orw1382_held_out_2.json.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Optional

FE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FE))

DEFAULT_SETS = (FE / "tests" / "support_orw1382_held_out.json", FE / "tests" / "support_orw1382_held_out_2.json")
OWNER = "c2-measure"
# The sets' board phases, as the engine names them (the nominee rule reads the phase's prefix).
PHASES = {"premiere": "premiere", "hoh": "hoh-competition", "nominations": "nominations", "veto": "veto-ceremony",
          "eviction": "eviction", "jury": "jury", "finale": "finale"}


def _hid(name: str) -> str:
    return "hg:" + re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")


def _node(name):
    return {"id": _hid(name), "name": str(name), "announced": True} if name else None


def snapshot(board: dict) -> dict:
    """The check's snapshot for one board: the house (active + evicted), the phase, the week and the ceremony."""
    evicted = [n for n in (board.get("evicted") or []) if n]
    active = [n for n in (board.get("houseguests") or []) if n and n not in evicted]
    house = [{"id": _hid(n), "name": n, "status": "active"} for n in active]
    house += [{"id": _hid(n), "name": n, "status": "evicted"} for n in evicted]
    phase = str(board.get("phase") or "")
    veto = {"holder": _node(board.get("veto_holder"))}
    if board.get("veto_used") is not None:
        veto["used"] = bool(board.get("veto_used"))
    cer = {"hoh": _node(board.get("hoh")), "nominees": [_node(n) for n in (board.get("nominees") or []) if n], "veto": veto, "announced": True}
    snap = {"phase": PHASES.get(phase, phase), "week": board.get("week") or 1, "house": house, "ceremony": cer, "beatSeq": 1}
    if isinstance(board.get("unpromised"), list):  # ORW-1576: who the engine says has made the player no promise ([{name, about: nomination|veto}]), the promise rule's frame
        snap["unpromised"] = [dict(u) for u in board["unpromised"] if isinstance(u, dict)]
    if isinstance(board.get("last_vote"), dict):
        snap["lastVote"] = dict(board["last_vote"])
    return snap


BASELINE = "same"  # "same": the turn started on the row's board; "none": no starting board is known (the outcome rules fail open)


async def judge_async(text: str, board: dict, baseline: Optional[str] = None) -> "list[str]":
    """The rules that flag this sentence on this board (sorted, unique)."""
    from routes import chat_helpers as ch
    from src import one_check
    from src.one_check_rules import fact_judge as fj
    from src.one_check_rules.scene import live_signature
    snap = snapshot(board)
    if (baseline or BASELINE) == "same":
        ch._LAST_BEAT_SIG[ch._desync_key(OWNER)] = live_signature(snap)  # the turn started on this same board
    else:
        ch._LAST_BEAT_SIG.pop(ch._desync_key(OWNER), None)
    ctx = one_check.CheckContext(OWNER, "game", reader=lambda o: snap)
    token = fj.UNMETERED.set(True)  # the rewrite-rate limit is for player turns: a labelled set is mostly wrong sentences on purpose
    try:
        res = await one_check.run_check(ctx, text)
    finally:
        fj.UNMETERED.reset(token)
    return sorted({f.rule for f in tuple(res.findings) + tuple(res.counted)})


def judge(text: str, board: dict) -> "list[str]":
    return asyncio.run(judge_async(text, board))


def measure(path: Path) -> dict:
    return asyncio.run(measure_async(path))


async def measure_async(path: Path, baseline: Optional[str] = None, score: "Optional[tuple[str, ...]]" = None) -> dict:
    """`score` (ORW-1249 C.2): when given, only these rules count toward caught and false positives (the rules that would act at go-live);
    every rule's catches and false positives stay in `by_rule`, and the others are listed in `counted_beside`. None scores every rule."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    boards = {b["id"]: b for b in doc["boards"]}
    out = {"set": path.name, "must_catch": 0, "caught": 0, "keep": 0, "false_positives": 0,
           "by_rule": {}, "missed_ids": [], "flagged_keep_ids": []}
    if score is not None:
        out["scored_rules"] = sorted(score)
    by_rule: "dict[str, Counter]" = {}
    for s in doc["sentences"]:
        all_rules = await judge_async(s["text"], boards[s["board"]], baseline)
        rules = all_rules if score is None else [r for r in all_rules if r in score]
        must = s["label"] == "must_catch"
        out["must_catch" if must else "keep"] += 1
        if must:
            out["caught"] += bool(rules)
            if not rules:
                out["missed_ids"].append(s["id"])
        elif rules:
            out["false_positives"] += 1
            out["flagged_keep_ids"].append(s["id"])
        for r in all_rules:
            by_rule.setdefault(r, Counter())["catch" if must else "fp"] += 1
    out["by_rule"] = {r: dict(c) for r, c in sorted(by_rule.items())}
    if score is not None:
        out["counted_beside"] = {r: c for r, c in out["by_rule"].items() if r not in score}
    return out


def _rates(r: dict) -> dict:
    flagged = r["caught"] + r["false_positives"]
    return {"recall": r["caught"] / r["must_catch"] if r["must_catch"] else None,
            "fp_rate": r["false_positives"] / r["keep"] if r["keep"] else None,
            "precision": r["caught"] / flagged if flagged else None}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("sets", nargs="*", type=Path)
    ap.add_argument("--json", action="store_true", help="print one JSON document")
    ap.add_argument("--baseline", choices=("same", "none"), default="same",
                    help="the turn's starting board: the row's own board (default: a quiet turn) or unknown")
    ap.add_argument("--ids", action="store_true", help="also list missed / falsely flagged row ids (never text)")
    a = ap.parse_args(argv)
    global BASELINE
    BASELINE = a.baseline
    from src import one_check
    from src.one_check_rules import register_all
    one_check.reset_registry()
    register_all()
    results = [measure(p) for p in (a.sets or DEFAULT_SETS)]
    total = {k: sum(r[k] for r in results) for k in ("must_catch", "caught", "keep", "false_positives")}
    report = {"baseline": BASELINE, "sets": [{**r, **_rates(r)} for r in results], "overall": {**total, **_rates(total)}}
    if not a.ids:
        for r in report["sets"]:
            r.pop("missed_ids"), r.pop("flagged_keep_ids")
    if a.json:
        print(json.dumps(report, indent=1))
        return 0
    f = lambda x: "n/a" if x is None else f"{x:.3f}"
    for r in report["sets"] + [{"set": "overall", **report["overall"]}]:
        print(f"{r['set']}: recall {r['caught']}/{r['must_catch']} ({f(r['recall'])}), false positives {r['false_positives']}/{r['keep']}"
              f" ({f(r['fp_rate'])}), precision {f(r['precision'])}")
        for rule, c in (r.get("by_rule") or {}).items():
            print(f"    {rule}: catches {c.get('catch', 0)}, false positives {c.get('fp', 0)}")
        if a.ids and "missed_ids" in r:
            print(f"    missed: {r['missed_ids']}\n    flagged keep: {r['flagged_keep_ids']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
