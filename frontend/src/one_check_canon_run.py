"""ORW-1531: measure the `canon-judge` rule (it already acts by default and has never been measured) from INSIDE the running app (its own utility model, endpoint and key), over the
labelled set `tests/support_orw1531_canon.json` (roles only). Counts, rates, latencies and the ids of the rows it got wrong: no text, no key, no address.

Ops-file trigger (no admin login), as the fact judge's: when `<ops_dir>/one-check-canon-requested` exists the app deletes it, runs, and writes
`<ops_dir>/one-check-canon-result.json`. One utility-model call per row. No game is read or written, and the rule's mode is not changed.

The bar for it to keep acting: precision at least 0.9, recall at least 0.75, the call's p95 at most 1.2 s, no failed call.
"""
from __future__ import annotations

import asyncio
import json
import os
import time

from src import ops_run_status

_FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(_FRONTEND, "tests", "support_orw1531_canon.json")
REQUEST_FLAG = "one-check-canon-requested"
RESULT_FILE = "one-check-canon-result.json"
OWNER = "canon-measure"


async def run(*, call=None, endpoint=None, path: str = FIXTURE) -> dict:
    from src import one_check
    from src.one_check_rules import canon_judge as cj
    from src.one_check_speech_run import verdict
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
    log: list = []
    token = cj.OVERRIDE.set((endpoint, call, log))  # this task only
    caught = must = fp = keep = 0
    missed, flagged, forms = [], [], {}
    t0 = time.monotonic()
    try:
        snap = {"house": doc["house"]}
        for row in doc["rows"]:
            ctx = one_check.CheckContext(OWNER, "game", reader=lambda o: snap)
            ctx.side[cj.SIDE] = doc["scenes"][row["scene"]]
            hit = bool(await cj.judge_hits(row["text"], snap, ctx))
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
    finally:
        cj.OVERRIDE.reset(token)
    ms = sorted(x for x in log if isinstance(x, float))
    errors: dict = {}
    for x in log:
        if isinstance(x, str):
            errors[x] = errors.get(x, 0) + 1
    p50 = round(ms[len(ms) // 2]) if ms else None
    p95 = round(ms[min(len(ms) - 1, int(len(ms) * 0.95))]) if ms else None
    return {"model": endpoint[1], "mustCatch": must, "caught": caught, "keep": keep, "falsePositives": fp, "missedIds": missed, "flaggedKeepIds": flagged, "byForm": forms,
            "calls": len(log), "p50Ms": p50, "p95Ms": p95, "errors": errors, "seconds": round(time.monotonic() - t0, 1), "verdict": verdict(caught, must, fp, p95, errors)}


async def serve_ops_flag(ops_dir: str, *, call=None, endpoint=None) -> bool:
    """Consume the flag, run, write the result atomically. Returns True when it ran. Never raises."""
    flag = os.path.join(ops_dir, REQUEST_FLAG)
    if not os.path.exists(flag):
        return False
    try:
        os.remove(flag)
    except OSError:
        return False
    ops_run_status.started(ops_dir, RESULT_FILE)
    try:
        ev = await run(call=call, endpoint=endpoint)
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
