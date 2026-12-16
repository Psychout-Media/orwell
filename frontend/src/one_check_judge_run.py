"""ORW-1249 C.2: measure the fact judge from INSIDE the running app (its own utility model, endpoint and key), over the ORW-1382
labelled sets, through the C.2 harness (`scripts/orw1249_c2_measure.py`). Counts, rates, latencies, tokens and cost only: no row
text, no key, and row ids only for set 1 (set 2 is the sealed verdict set).

Ops-file trigger (no admin login), mirroring the reading-corpus one: when `<ops_dir>/one-check-judge-requested` exists the app
deletes it, runs, and writes `<ops_dir>/one-check-judge-result.json`. The flag's content picks the run:
  empty or "set1"  tune run: set 1 only (as often as wanted);
  "promise"        ORW-1576: the promise rule on its own 22-row set, four runs each (no sealed set involved);
  "verdict"        set 1 and the sealed set 2. Set 2 runs ONCE: a marker file records the run, and a second "verdict" is refused.

The verdict (C.2, the Coordinator 2026-12-04): on each set, the whole one check (every rule) catches at least 17 of 18 must-catch
rows and flags at most 1 of 18 keep rows, overall precision at least 0.9, and the judge's call p95 at most 1.2 s. It is judged with
the turn's start unknown (`none`: the sets label sentences against a board, not a turn). `same` (a quiet turn: the start is the row's
board) is reported beside it; since ORW-1525 a quiet turn sends what `none` sends, so the two must agree.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import time

from src import ops_run_status

_FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REQUEST_FLAG = "one-check-judge-requested"
RESULT_FILE = "one-check-judge-result.json"
SET2_MARKER = "one-check-judge-set2-used"
BAR = {"min_recall_rows": 17, "max_fp_rows": 1, "min_precision": 0.9, "max_p95_ms": 1200}


def _harness():
    spec = importlib.util.spec_from_file_location("_orw1249_c2_measure", os.path.join(_FRONTEND, "scripts", "orw1249_c2_measure.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def _rule_only(r: dict, rule: str) -> dict:
    c = r["by_rule"].get(rule, {})
    return {"caught": c.get("catch", 0), "false_positives": c.get("fp", 0)}


def verdict(sets: "list[dict]", p95_ms) -> dict:
    """Per set: the whole check's recall rows and keep-row flags against the bar; overall precision; the judge's p95."""
    fails = []
    for r in sets:
        if r["caught"] < BAR["min_recall_rows"]:
            fails.append(f"{r['set']}: recall {r['caught']}/{r['must_catch']}")
        if r["false_positives"] > BAR["max_fp_rows"]:
            fails.append(f"{r['set']}: false positives {r['false_positives']}/{r['keep']}")
    caught = sum(r["caught"] for r in sets)
    flagged = caught + sum(r["false_positives"] for r in sets)
    prec = caught / flagged if flagged else 0.0
    if prec < BAR["min_precision"]:
        fails.append(f"precision {prec:.3f}")
    if p95_ms is None or p95_ms > BAR["max_p95_ms"]:
        fails.append(f"judge p95 {p95_ms} ms")
    return {"pass": not fails, "fails": fails, "precision": round(prec, 4), "bar": BAR}


async def run(mode: str = "set1", *, call=None, endpoint=None, ops_dir: str = "") -> dict:
    from src.one_check_rules import fact_judge as fj, register_all
    h = _harness()
    paths = list(h.DEFAULT_SETS[:1] if mode != "verdict" else h.DEFAULT_SETS)
    missing = [os.path.basename(str(p)) for p in paths if not os.path.exists(p)]
    if missing:
        return {"error": "fixtures-missing", "missing": missing}
    if endpoint is None:
        from src.endpoint_resolver import resolve_endpoint
        url, model, headers = resolve_endpoint("utility")
        if not (url and model):
            return {"error": "no utility model and endpoint configured"}
        endpoint = (url, model, headers)
    if call is None:
        from src.llm_core import llm_tool_call_async as call
    token = fj.OVERRIDE.set((endpoint, call))  # this task only: live turns keep the setting
    from src.one_check import go_live_rules
    go_live = go_live_rules()  # ORW-1249 C.2: the verdict scores the rules that would act at go-live; the rest are reported beside
    out: dict = {"mode": mode, "model": endpoint[1], "goLiveRules": list(go_live), "runs": {}}
    try:
        register_all()  # idempotent; the live mode table and counters are left alone
        for baseline in ("none", "same"):
            fj.reset_stats()
            t0 = time.monotonic()
            sets = [await h.measure_async(p, baseline, score=go_live) for p in paths]
            st = fj.stats()
            rows = sum(r["must_catch"] + r["keep"] for r in sets)
            for k, r in enumerate(sets):
                r.update(h._rates(r))
                r["factJudgeOnly"] = _rule_only(r, fj.RULE)
                if k >= 1:  # the sealed set: no ids
                    r.pop("missed_ids", None), r.pop("flagged_keep_ids", None)
                else:
                    r["missed_ids"], r["flagged_keep_ids"] = r.get("missed_ids", []), r.get("flagged_keep_ids", [])
            out["runs"][baseline] = {
                "sets": sets, "judge": st, "seconds": round(time.monotonic() - t0, 1),
                "perTurn": {"calls": round(st["calls"] / rows, 3) if rows else None,
                            "promptTokens": round(st["promptTokens"] / rows) if rows else None,
                            "completionTokens": round(st["completionTokens"] / rows) if rows else None,
                            "costUsd": round(st["costUsd"] / rows, 7) if rows and not st["costUnknownCalls"] else None},
                "verdict": verdict(sets, st["p95Ms"])}
    finally:
        fj.OVERRIDE.reset(token)
    out["verdict"] = out["runs"]["none"]["verdict"]
    return out


PROMISE_SET = "support_orw1576_hoh_promise.json"
PROMISE_RUNS = 4


async def run_promise(*, call=None, endpoint=None) -> dict:
    """ORW-1576: the promise rule on its own labelled set (`support_orw1576_hoh_promise.json`: 10 phrasings of a promise the engine never decided, 12 lines that are not one), `PROMISE_RUNS` runs each.
    Pass: every must-catch row caught in every run, and no keep row flagged in any run. Row ids and counts only (the set is a tuning set, not sealed)."""
    from src.one_check_rules import fact_judge as fj, register_all
    h = _harness()
    path = h.FE / "tests" / PROMISE_SET
    if not os.path.exists(path):
        return {"error": "fixtures-missing", "missing": [PROMISE_SET]}
    if endpoint is None:
        from src.endpoint_resolver import resolve_endpoint
        url, model, headers = resolve_endpoint("utility")
        if not (url and model):
            return {"error": "no utility model and endpoint configured"}
        endpoint = (url, model, headers)
    if call is None:
        from src.llm_core import llm_tool_call_async as call
    token = fj.OVERRIDE.set((endpoint, call))
    out: dict = {"mode": "promise", "model": endpoint[1], "runs": PROMISE_RUNS}
    try:
        register_all()
        missed: dict = {}
        flagged: dict = {}
        must = keep = 0
        for _ in range(PROMISE_RUNS):
            r = await h.measure_async(path, "none", score=None)
            must, keep = r["must_catch"], r["keep"]
            for i in r["missed_ids"]:
                missed[i] = missed.get(i, 0) + 1
            for i in r["flagged_keep_ids"]:
                flagged[i] = flagged.get(i, 0) + 1
    finally:
        fj.OVERRIDE.reset(token)
    out.update({"mustCatch": must, "keep": keep, "missedCounts": missed, "flaggedKeepCounts": flagged, "pass": not missed and not flagged})
    return out


async def serve_ops_flag(ops_dir: str, *, call=None, endpoint=None) -> bool:
    """Consume the flag, run, write the result atomically. Returns True when it ran. Never raises."""
    flag = os.path.join(ops_dir, REQUEST_FLAG)
    if not os.path.exists(flag):
        return False
    try:
        with open(flag, encoding="utf-8") as fh:
            mode = (fh.read().strip().lower() or "set1")
        os.remove(flag)
    except OSError:
        return False
    ops_run_status.started(ops_dir, RESULT_FILE)
    mode = mode if mode in ("verdict", "promise") else "set1"
    marker = os.path.join(ops_dir, SET2_MARKER)
    if mode == "verdict" and os.path.exists(marker):
        ev = {"error": "set-2-already-used", "mode": mode}
    else:
        if mode == "verdict":
            try:
                with open(marker, "w", encoding="utf-8") as fh:
                    fh.write(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + "\n")
            except OSError:
                return False
        try:
            ev = await (run_promise(call=call, endpoint=endpoint) if mode == "promise" else run(mode, call=call, endpoint=endpoint, ops_dir=ops_dir))
        except Exception as e:  # failsoft-ok: the reason (class only) is the result
            ev = {"error": type(e).__name__, "mode": mode}
    ev["finishedAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    tmp = os.path.join(ops_dir, RESULT_FILE + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(ev, fh, indent=1)
        os.replace(tmp, os.path.join(ops_dir, RESULT_FILE))
    except OSError:
        return False
    return True


async def watch_ops_flag(interval_s: float = 5.0) -> None:
    from routes.admin_update_routes import _ops_dir
    ops_run_status.mark_interrupted(_ops_dir(), RESULT_FILE)
    while True:
        try:
            await serve_ops_flag(_ops_dir())
        except Exception:  # failsoft-ok: a watcher never dies on one bad pass
            pass
        await asyncio.sleep(interval_s)
