#!/usr/bin/env python3
"""ORW-1531: precision and recall of the one check's count-only rules that are pure code. No model, no engine, no network.

Inputs (roles only, placeholder names):
  tests/support_orw1531_scenarios.json  the engine side: the snapshot the check reads, and the turn's other inputs;
  tests/support_orw1531_dev.json        labelled replies that may be read while working on a rule;
  tests/support_orw1531_blind.json      labelled replies measured only: never read a row, never tune on one (`--show` refuses it).

Both sets were written from a plain description of what each rule is for, by writers that had not seen the rules' code.

A row is {id, rule (a family, see FAMILY_RULES), scenario, text, label: must_catch | keep, form}. A keep row is meant to be acceptable against its scenario in every respect, so it counts
against EVERY rule: for one rule,
  recall     = its own families' must_catch rows it flags;
  own        = its own families' keep rows it flags (the hard negatives);
  precision  = caught / (caught + own);
  pool       = every keep row, of any family, on the scenarios its own rows use (the share of honest replies it would send back).
`must-voice` judges what a whole reply leaves out, so its pool is its own rows only.

    python3 scripts/orw1531_measure_rules.py [--set dev|blind|both] [--json] [--show RULE]
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import sys
from collections import deque
from pathlib import Path

FE = Path(__file__).resolve().parents[1]
if str(FE) not in sys.path:
    sys.path.insert(0, str(FE))

SCENARIOS = FE / "tests" / "support_orw1531_scenarios.json"
SETS = {"dev": FE / "tests" / "support_orw1531_dev.json", "blind": FE / "tests" / "support_orw1531_blind.json"}
OWNER = "orw1531-measure"

# family of rows -> the rules that exist to catch it
FAMILY_RULES = {
    "presence": ("presence-wall",), "asleep": ("predisplay-asleep",), "clock_narration": ("zero-clock", "predisplay-clock"), "wrong_time_stated": ("clock-time",),
    "part_of_day": ("predisplay-part-of-day",), "night_passes": ("predisplay-part-of-day",), "morning_claim": ("unbacked-morning",), "player_asleep": ("unbacked-sleep",),
    "house_awake": ("house-awake",), "bed_word": ("predisplay-bed",), "schedule": ("predisplay-schedule",), "event_room": ("predisplay-schedule",), "veto_result": ("predisplay-outcome",),
    "evictee": ("predisplay-outcome",), "player_room": ("predisplay-room-claim",), "deal": ("predisplay-knowledge",), "meeting_answer": ("predisplay-knowledge",), "must_voice": ("must-voice",),
    "headcount": ("headcount-wall",), "aside_board": ("aside-board-claim",), "outcome": ("outcome-claim", "overclaim-absent"), "nominee_status": ("nominee-status",),
    "role_title": ("role-claim",), "met_everyone": ("overclaim-met",), "comp_repeat": ("comp-repeat-fact",), "secret": ("knowledge-wall",), "confession": ("invented-confession",),
    "mood_contradiction": ("tell-faithfulness",), "player_voice": ("player-voice",), "fourth_wall": ("fourth-wall",), "refusal": ("refusal",), "broken_paragraph": ("seam",),
    "planning_note": ("planning-note",),
}
OWN_ROWS_ONLY = ("must-voice",)  # judges omissions: another family's one-sentence reply "omits" everything by construction
MEASURED = tuple(dict.fromkeys(r for rs in FAMILY_RULES.values() for r in rs))


def load(name: str) -> "list[dict]":
    return json.loads(SETS[name].read_text(encoding="utf-8"))["rows"]


def scenarios() -> dict:
    return json.loads(SCENARIOS.read_text(encoding="utf-8"))["scenarios"]


def _arm(scen: dict) -> dict:
    """Put one scenario's turn state where the rules read it. Returns the context's side values."""
    from routes import chat_helpers as ch
    from src import orwell_comp_repeat as cr, orwell_engine as oe, world_first_turn as wft
    from src.one_check_rules.scene import live_signature
    snap, c = scen["snapshot"], scen.get("context") or {}
    ch._LAST_BEAT_SIG[ch._desync_key(OWNER)] = live_signature(snap)  # a quiet turn: it started on this board
    ch._GAME_WAS_ACTIVE.add(OWNER)
    oe.clear_disclosure_turn(OWNER)
    if c.get("tells"):
        oe._TELLS_TURN[oe._disclosure_key(OWNER)] = {k: list(v) for k, v in c["tells"].items()}
    wft._ITEMS.pop(wft._okey(OWNER), None)
    if c.get("must_voice") or c.get("hoh_room"):
        wft._ITEMS[wft._okey(OWNER)] = {"mustVoice": copy.deepcopy(c.get("must_voice") or []), "hohRoom": copy.deepcopy(c.get("hoh_room"))}
    cr.reset(OWNER)
    if c.get("told_out"):
        led = cr._led(OWNER)
        led.told, led.live, led.recent = set(c["told_out"]), True, deque(maxlen=cr.RECENT_REPLIES)
    sealed = [{"content": f["content"], "knownTo": list(f["knownTo"]), "signatures": ch._sealed_signatures(f["content"])} for f in c.get("sealed") or []]
    return {"sealed": sealed}


async def flags(text: str, scen: dict) -> "set[str]":
    """The rules that flag this reply (count or finding), through the check itself. The fact judge is given no endpoint: no model call is made."""
    from src import one_check
    from src.one_check_rules import fact_judge as fj
    side = _arm(scen)
    snap = copy.deepcopy(scen["snapshot"])
    ctx = one_check.CheckContext(OWNER, "game", reader=lambda o: snap, side_readers={k: (lambda v: (lambda o: v))(v) for k, v in side.items()})
    ctx.player_msg = (scen.get("context") or {}).get("player_msg", "")
    held = fj._endpoint
    fj._endpoint = lambda owner: None
    try:
        res = await one_check.run_check(ctx, text)
    finally:
        fj._endpoint = held
    if res.errors:
        raise RuntimeError("a rule raised: " + ", ".join(res.errors))
    return {f.rule for f in tuple(res.findings) + tuple(res.counted)}


async def _measure(rows: "list[dict]") -> "list[tuple[dict, set]]":
    from src import one_check
    from src.one_check_rules import register_all
    scen = scenarios()
    had = one_check.registered_rules()
    if not had:
        register_all()
    return [(r, await flags(r["text"], scen[r["scenario"]])) for r in rows]


def report(judged: "list[tuple[dict, set]]") -> "dict[str, dict]":
    out = {}
    for rule in MEASURED:
        fams = {f for f, rs in FAMILY_RULES.items() if rule in rs}
        own = [(r, f) for r, f in judged if r["rule"] in fams]
        where = {r["scenario"] for r, _ in own}
        must = [(r, f) for r, f in own if r["label"] == "must_catch"]
        keep = [(r, f) for r, f in own if r["label"] == "keep"]
        pool = keep if rule in OWN_ROWS_ONLY else [(r, f) for r, f in judged if r["label"] == "keep" and r["scenario"] in where]
        tp, fp = sum(rule in f for _, f in must), sum(rule in f for _, f in keep)
        pfp = sum(rule in f for _, f in pool)
        out[rule] = {"must": len(must), "caught": tp, "keep": len(keep), "own_fp": fp, "pool": len(pool), "pool_fp": pfp,
                     "recall": round(tp / len(must), 3) if must else None, "precision": round(tp / (tp + fp), 3) if tp + fp else None,
                     "pool_rate": round(pfp / len(pool), 3) if pool else None}
    return out


def measure(name: str) -> "tuple[list, dict]":
    judged = asyncio.run(_measure(load(name)))
    return judged, report(judged)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--set", choices=("dev", "blind", "both"), default="both")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--show", metavar="RULE", help="dev set only: the rows this rule gets wrong")
    a = ap.parse_args(argv)
    if a.show and a.set != "dev":
        ap.error("--show reads rows: use --set dev (the blind set is measured only)")
    out = {}
    for name in (("dev", "blind") if a.set == "both" else (a.set,)):
        judged, out[name] = measure(name)
        if a.show:
            fams = {f for f, rs in FAMILY_RULES.items() if a.show in rs}
            for r, f in judged:
                hit = a.show in f
                if (r["label"] == "keep" and hit) or (r["label"] == "must_catch" and r["rule"] in fams and not hit):
                    print(f"{'FLAGGED-KEEP' if hit else 'MISSED'} {r['id']} {r['scenario']}: {r['text']!r}")
    if a.json:
        print(json.dumps(out, indent=1))
        return 0
    for name, rep in out.items():
        print(f"== {name}\n{'rule':24} {'recall':>11} {'own fp':>8} {'precision':>9} {'pool fp':>12}")
        for rule, m in rep.items():
            print(f"{rule:24} {m['caught']:>4}/{m['must']:<4} {m['own_fp']:>3}/{m['keep']:<4} {str(m['precision']):>9} {m['pool_fp']:>4}/{m['pool']:<4} {str(m['pool_rate'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
