"""ORW-1530: measure the `speech-clock` rule from INSIDE the running app (its own utility model, endpoint and key), over the labelled set
`tests/support_orw1530_speech_clock.json` (roles only). Counts, rates, latencies, tokens and cost, and the ids of the rows it got wrong: no text, no key, no address.

Ops-file trigger (no admin login), as the fact judge's: when `<ops_dir>/one-check-speech-clock-requested` exists the app deletes it, runs, and writes
`<ops_dir>/one-check-speech-clock-result.json`. One utility-model call per row. No game is read or written, and the rule's mode is not changed.

The bar to let the rule act: precision at least 0.9, recall at least 0.75 (so a model that reports almost nothing cannot pass), the call's p95 at most 1.2 s, no failed call.
"""
from __future__ import annotations

import asyncio
import json
import os
import time

from src import ops_run_status

_FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(_FRONTEND, "tests", "support_orw1530_speech_clock.json")
REQUEST_FLAG = "one-check-speech-clock-requested"
RESULT_FILE = "one-check-speech-clock-result.json"
OWNER = "speech-clock-measure"
BAR = {"min_precision": 0.9, "min_recall": 0.75, "max_p95_ms": 1200}


def verdict(caught: int, must: int, fp: int, p95_ms, errors: dict) -> dict:
    recall = caught / must if must else 0.0
    precision = caught / (caught + fp) if caught + fp else 0.0
    fails = []
    if precision < BAR["min_precision"]:
        fails.append(f"precision {precision:.3f}")
    if recall < BAR["min_recall"]:
        fails.append(f"recall {recall:.3f}")
    if p95_ms is None or p95_ms > BAR["max_p95_ms"]:
        fails.append(f"p95 {p95_ms} ms")
    if errors:
        fails.append(f"{sum(errors.values())} failed calls")
    return {"pass": not fails, "fails": fails, "precision": round(precision, 4), "recall": round(recall, 4), "bar": BAR}


SETS = ("speech", "narration")  # ORW-1679: the flag file may name a set (its text); empty means the speech set. `narration` measures the `narration-time` rule over the fixture's `narration` rows.


async def run(*, call=None, endpoint=None, path: str = FIXTURE, set_key: str = "speech") -> dict:
    from src import one_check
    from src.one_check_rules import narration_time, speech_clock
    sc = narration_time if set_key == "narration" else speech_clock
    if not os.path.exists(path):
        return {"error": "fixtures-missing"}
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    if endpoint is None:
        from src.endpoint_resolver import resolve_endpoint
        url, model, headers = resolve_endpoint("utility")
        if not (url and model):
            return {"error": "no utility model and endpoint configured"}
        endpoint = (url, model, headers)
    if call is None:
        from src.llm_core import llm_tool_call_async as call
    token = sc.OVERRIDE.set((endpoint, call))  # this task only: live turns keep the rule counting
    caught = must = fp = keep = 0
    missed, flagged, forms = [], [], {}
    t0 = time.monotonic()
    try:
        speech_clock.reset_stats()
        for row in doc["narration" if set_key == "narration" else "sentences"]:
            snap = doc["clocks"][row["clock"]]
            hit = bool(await sc.judge_hits(row["text"], snap, one_check.CheckContext(OWNER, "game", reader=lambda o: snap)))
            f = forms.setdefault(row["form"], {"rows": 0, "flagged": 0})
            f["rows"] += 1
            f["flagged"] += hit
            if row["label"] == "must_catch":
                must += 1
                caught += hit
                if not hit:
                    missed.append(row["id"])
            else:
                keep += 1
                fp += hit
                if hit:
                    flagged.append(row["id"])
        st = speech_clock.stats()
    finally:
        sc.OVERRIDE.reset(token)
    rows = must + keep
    return {"model": endpoint[1], "mustCatch": must, "caught": caught, "keep": keep, "falsePositives": fp, "missedIds": missed, "flaggedKeepIds": flagged, "byForm": forms,
            "set": set_key, "judge": st, "seconds": round(time.monotonic() - t0, 1),
            "costPerCallUsd": round(st["costUsd"] / rows, 7) if rows and not st["costUnknownCalls"] else None,
            "verdict": verdict(caught, must, fp, st["p95Ms"], st["errors"])}


async def serve_ops_flag(ops_dir: str, *, call=None, endpoint=None) -> bool:
    """Consume the flag, run, write the result atomically. Returns True when it ran. Never raises."""
    flag = os.path.join(ops_dir, REQUEST_FLAG)
    if not os.path.exists(flag):
        return False
    try:
        with open(flag, encoding="utf-8") as fh:
            want = fh.read(64).strip().lower()
    except OSError:
        want = ""
    set_key = want if want in SETS else "speech"
    try:
        os.remove(flag)
    except OSError:
        return False
    ops_run_status.started(ops_dir, RESULT_FILE)
    try:
        ev = await run(call=call, endpoint=endpoint, set_key=set_key)
    except Exception as e:  # failsoft-ok: the reason (class only) is the result
        ev = {"error": type(e).__name__}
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
