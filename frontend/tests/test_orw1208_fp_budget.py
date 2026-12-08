"""ORW-1208 (item 2, with ORW-1366): the false-positive budget of the deleting reply guards, measured on the ORW-1241 replay fixtures.

Each fixture in fixtures/replay_turns.json pins the verdict a guard SHOULD give on an invented turn shaped like a real one. For the guards whose verdict deletes
narration, a fixture that pins "no cut" but gets a cut is a false positive (harmless text the player would lose), and one that pins a cut but gets none is a miss
(a false claim that would reach the player). This file counts both per guard on every run and holds each guard to its budget:

- false positives may never rise above FP_BUDGET (a guard change that deletes more harmless text fails here, with the fixtures named);
- misses may never rise above MISS_BUDGET;
- when a count falls below its budget the run says so, and the budget is lowered in the same change (a ratchet: it only goes down).

The counts print as one REPLAYBUDGET line per guard (numbers and fixture ids only, never text), so the nightly and weekly reports can read them. Roles and invented
lines only; no model, no network, no engine.
"""
import importlib
import json
import pathlib

import pytest

h = importlib.import_module("tests.test_orw1241_replay_harness")

# The guards whose verdict removes text from a reply (the others in the harness decide levers or engine writes).
DELETING = ("zero_clock", "empty_room", "vote_pattern", "headcount", "clock_misstated")

# Measured on main 2026-12-01. Ratchet: lower a number when a fix makes it pass; never raise one.
FP_BUDGET = {"zero_clock": 2, "empty_room": 0, "vote_pattern": 1, "headcount": 0, "clock_misstated": 0}  # zero_clock ck-08, ck-09; vote_pattern vt-07
MISS_BUDGET = {"zero_clock": 0,  # ck-12 passes since ORW-1236
                "empty_room": 0, "vote_pattern": 0, "headcount": 0, "clock_misstated": 0}


def _cuts(kind, verdict):
    return bool(verdict) if kind != "empty_room" else len(verdict) > 0


def _measure(monkeypatch):
    out = {k: {"fp": [], "miss": [], "n": 0} for k in DELETING}
    for fx in h.FIXTURES:
        if fx["kind"] not in DELETING:
            continue
        got = h.DECIDERS[fx["kind"]](fx["input"], monkeypatch)
        want_cut, did_cut = _cuts(fx["kind"], fx["expect"]), _cuts(fx["kind"], got)
        row = out[fx["kind"]]
        row["n"] += 1
        if did_cut and not want_cut:
            row["fp"].append(fx["id"])
        elif want_cut and not did_cut:
            row["miss"].append(fx["id"])
    return out


def test_deleting_guards_stay_within_their_false_positive_budget(monkeypatch, capsys):
    m = _measure(monkeypatch)
    over, under = [], []
    for k in DELETING:
        r = m[k]
        print(f"REPLAYBUDGET {k} fixtures {r['n']} false-positives {len(r['fp'])}/{FP_BUDGET[k]} {','.join(r['fp']) or '-'} misses {len(r['miss'])}/{MISS_BUDGET[k]} {','.join(r['miss']) or '-'}")
        if len(r["fp"]) > FP_BUDGET[k]:
            over.append(f"{k}: {len(r['fp'])} false positives over the budget of {FP_BUDGET[k]} ({', '.join(r['fp'])})")
        if len(r["miss"]) > MISS_BUDGET[k]:
            over.append(f"{k}: {len(r['miss'])} misses over the budget of {MISS_BUDGET[k]} ({', '.join(r['miss'])})")
        if len(r["fp"]) < FP_BUDGET[k] or len(r["miss"]) < MISS_BUDGET[k]:
            under.append(k)
    if under:
        print(f"REPLAYBUDGET below budget for {', '.join(under)}: lower FP_BUDGET / MISS_BUDGET in this file (the ratchet only goes down)")
    assert not over, "a deleting reply guard went over its budget:\n" + "\n".join(over)


def test_every_deleting_guard_has_a_budget_and_fixtures():
    kinds = {fx["kind"] for fx in h.FIXTURES}
    for k in DELETING:
        assert k in h.DECIDERS and k in kinds, f"{k} has no decider or no fixture"
        assert k in FP_BUDGET and k in MISS_BUDGET
