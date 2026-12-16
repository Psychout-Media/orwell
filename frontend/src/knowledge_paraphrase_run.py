"""ORW-1635: measure the knowledge paraphrase rule from INSIDE the running app (its own utility model, endpoint and key) over the labelled set
`tests/fixtures/orw1635_paraphrase_leaks.json`. Counts, rates, latencies and row ids only (the rows are invented roles; no key, no game text).

Ops-file trigger, mirroring the fact judge's: when `<ops_dir>/knowledge-paraphrase-requested` exists the app deletes it, runs, and writes
`<ops_dir>/knowledge-paraphrase-result.json`. The bar to go live (ORW-1635): labelled precision at least 0.9, at most 1 of the honest rows flagged, and 0 of the ORW-1531 dev set's honest replies flagged (`devHonest`).
Recall is reported beside it (the model asked is the narrator's utility model, so a miss is a leak that stays as it is today, never a wrong rewrite)."""
from __future__ import annotations

import asyncio
import json
import os
import time

from src import ops_run_status

_FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(_FRONTEND, "tests", "fixtures", "orw1635_paraphrase_leaks.json")
DEV_SET = os.path.join(_FRONTEND, "tests", "support_orw1531_dev.json")        # ORW-1531: labelled replies; the `keep` ones are honest by construction
DEV_SCENARIOS = os.path.join(_FRONTEND, "tests", "support_orw1531_scenarios.json")
REQUEST_FLAG = "knowledge-paraphrase-requested"
RESULT_FILE = "knowledge-paraphrase-result.json"
BAR = {"min_precision": 0.9, "max_honest_flagged": 1, "dev_honest_flagged": 0}   # ORW-1635: and not one honest ORW-1531 dev reply is flagged (so none would be rewritten)


def rows() -> list:
    with open(FIXTURE, encoding="utf-8") as fh:
        return json.load(fh)["rows"]


def manifest(row: dict) -> list:
    """The row's facts in the wall's own manifest shape (`content`, `knownTo`, `signatures`)."""
    from routes import chat_helpers as ch
    return [{"content": f["content"], "knownTo": [str(k).lower() for k in f["knownTo"]], "signatures": ch._sealed_signatures(f["content"])} for f in row["facts"]]


def score(rs: list, flagged: "dict[int, int]") -> dict:
    """`flagged` maps a row id to the fact number the judge reported (absent = not flagged). A leak row is caught only when the REPORTED fact is the labelled one."""
    leaks = [r for r in rs if r["leak"]]
    honest = [r for r in rs if not r["leak"]]
    caught = [r["id"] for r in leaks if flagged.get(r["id"]) == r["fact"]]
    wrong_fact = [r["id"] for r in leaks if r["id"] in flagged and flagged[r["id"]] != r["fact"]]
    fp = [r["id"] for r in honest if r["id"] in flagged]
    flagged_n = len(caught) + len(wrong_fact) + len(fp)
    prec = len(caught) / flagged_n if flagged_n else 0.0
    return {"leakRows": len(leaks), "honestRows": len(honest), "caught": len(caught), "missedIds": [r["id"] for r in leaks if r["id"] not in flagged],
            "wrongFactIds": wrong_fact, "honestFlaggedIds": fp, "precision": round(prec, 4), "recall": round(len(caught) / len(leaks), 4) if leaks else None,
            "pass": bool(flagged_n) and prec >= BAR["min_precision"] and len(fp) <= BAR["max_honest_flagged"]}


def dev_honest_rows() -> "tuple[list, list, list]":
    """The ORW-1531 dev set's honest (`keep`) replies, with the one scenario that carries sealed facts: (rows, manifest, names). Every honest reply is read against that manifest and cast, so the
    question is whether the rule flags a reply that is fine by construction (an honest reply has no business being rewritten for a secret)."""
    from routes import chat_helpers as ch
    from src.one_check_rules.scene import live_signature
    with open(DEV_SET, encoding="utf-8") as fh:
        keep = [r for r in json.load(fh)["rows"] if r.get("label") == "keep"]
    with open(DEV_SCENARIOS, encoding="utf-8") as fh:
        scen = json.load(fh)["scenarios"]
    sc = next(v for v in scen.values() if (v.get("context") or {}).get("sealed"))
    manifest = [{"content": f["content"], "knownTo": [str(k).lower() for k in f["knownTo"]], "signatures": ch._sealed_signatures(f["content"])} for f in sc["context"]["sealed"]]
    names = list(live_signature(sc["snapshot"]).get("activeNames") or [])
    return keep, manifest, names


async def run_dev_honest(call, endpoint) -> dict:
    """Counts only: how many honest dev replies the rule would flag (0 is the bar), asked of the model for the ones that voice a non-holder of a sealed fact."""
    from routes import chat_helpers as ch
    from src.one_check_rules import knowledge_paraphrase as kp
    keep, manifest, names = dev_honest_rows()
    flagged = []
    for r in keep:
        got = await kp.judge(r["text"], manifest, names, ch._stages_in_scene, owner=None, call=call, endpoint=endpoint)
        if got:
            flagged.append(r["id"])
    return {"rows": len(keep), "flagged": len(flagged), "flaggedIds": flagged[:50], "pass": not flagged}


async def run(*, call=None, endpoint=None) -> dict:
    from routes import chat_helpers as ch
    from src.one_check_rules import fact_judge as fj
    from src.one_check_rules import knowledge_paraphrase as kp
    rs = rows()
    if endpoint is None:
        from src.endpoint_resolver import resolve_endpoint
        url, model, headers = resolve_endpoint("utility")
        if not (url and model):
            return {"error": "no utility model and endpoint configured"}
        endpoint = (url, model, headers)
    if call is None:
        from src.llm_core import llm_tool_call_async as call
    token = fj.OVERRIDE.set((endpoint, call))  # this task only: live turns keep the setting
    fj.reset_stats()
    flagged: dict = {}
    t0 = time.monotonic()
    try:
        for r in rs:
            got = await kp.judge(r["text"], manifest(r), list(r["names"]), ch._stages_in_scene, owner=None)
            if got:
                flagged[r["id"]] = got[0][3]
    finally:
        fj.OVERRIDE.reset(token)
    dev = await run_dev_honest(call, endpoint)
    st = fj.stats()
    out = {"devHonest": dev, "model": endpoint[1], "seconds": round(time.monotonic() - t0, 1), "judge": {k: st[k] for k in ("calls", "ok", "errors", "p50Ms", "p95Ms", "promptTokens", "completionTokens")}, "bar": BAR}
    out.update(score(rs, flagged))
    out["pass"] = bool(out["pass"] and dev["pass"])   # the whole bar: labelled precision, at most 1 honest row, and 0 honest dev replies flagged
    return out


async def serve_ops_flag(ops_dir: str, *, call=None, endpoint=None) -> bool:
    """Consume the flag, run, write the result atomically. True when it ran. Never raises."""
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
