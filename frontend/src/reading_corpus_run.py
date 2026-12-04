"""ORW-1289 (TC-3.1 criteria 2 and 4): run the REAL model through the reading call over the labelled corpus, from INSIDE the running app (the app's own default model, endpoint and auth). Admin-only
entry: `POST /api/orwell/admin/reading-corpus` (and the thin script `scripts/_verify_reading_corpus_live.py`). Returns counts and latencies only, never message text or a key."""
from __future__ import annotations

import asyncio
import importlib.util
import os
import time
from types import SimpleNamespace

GREEK = ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel"]
_FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _corpus():
    spec = importlib.util.spec_from_file_location("_reading_corpus_scorer", os.path.join(_FRONTEND, "tests", "_reading_corpus.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


async def run(limit: int = 0, *, call=None) -> dict:
    from core.database import ModelEndpoint, SessionLocal
    from src import reading_call as rc
    from src.agent_loop import _HOUSE_ROOMS
    from src.endpoint_resolver import resolve_session_headers
    from src.settings import get_setting
    if call is None:
        from src.llm_core import llm_tool_call_async as call
    corpus = _corpus()
    model = str(get_setting("default_model", "") or "")
    ep_id = str(get_setting("default_endpoint_id", "") or "")
    db = SessionLocal()
    try:
        ep = db.query(ModelEndpoint).filter(ModelEndpoint.id == ep_id).first() if ep_id else None
        url = str(getattr(ep, "base_url", "") or "")
        ep_owner = getattr(ep, "owner", None) or None  # the endpoint's own owner: with none given the resolver looks only at shared rows and finds no key for an owned endpoint
    finally:
        db.close()
    if not (model and url):
        return {"error": "no default model and endpoint configured"}
    headers = resolve_session_headers(SimpleNamespace(endpoint_url=url, model=model, headers=None, owner=ep_owner, endpoint_id=ep_id), ep_owner)  # the app's own auth resolution; never inspected here
    roster = {f"npc:{i + 1}": f"Role {g}" for i, g in enumerate(GREEK)}
    rows = corpus.rows()[: limit or None]
    sem = asyncio.Semaphore(4)
    results: list = [None] * len(rows)

    async def one(i: int, row: dict) -> None:
        async with sem:
            t0 = time.monotonic()
            r = await rc.read(row["text"], call=call, roster=roster, rooms=list(_HOUSE_ROOMS), here="living-room", url=url, model=model, headers=headers, timeout_s=20.0)
            results[i] = (r, (time.monotonic() - t0) * 1000.0)

    await asyncio.gather(*(one(i, r) for i, r in enumerate(rows)))
    correct = wrong = fb = 0
    errors: dict = {}  # why the calls failed: class, status and a short detail, counted (never a key, never message text)
    first_error = None
    misses: list = []
    outcomes: dict = {}
    for i, (row, (r, _ms)) in enumerate(zip(rows, results)):
        props = r["proposals"]
        outcomes[r["outcome"]] = outcomes.get(r["outcome"], 0) + 1
        fb += r["outcome"] != "read"
        if r.get("error"):
            first_error = first_error or r["error"]
            errors[r["error"]] = errors.get(r["error"], 0) + 1
        ok = corpus.first_matches(props, row)
        correct += ok
        if not ok:
            misses.append({"row": i, "want": row["acts"][0]["kind"], "got": props[0]["kind"] if props else None, "outcome": r["outcome"]})
            wrong += bool(props and props[0]["kind"] in corpus.COMMITTING)
    lat = sorted(ms for _, ms in results)
    n = len(rows)
    p95 = lat[min(n - 1, int(n * 0.95))] if n else 0.0
    rate = correct / n if n else 0.0
    return {"model": model, "n": n, "correct": correct, "rate": round(rate, 4), "wrongCommits": wrong, "fallbacks": fb, "outcomes": outcomes, "firstError": first_error, "errors": dict(sorted(errors.items(), key=lambda kv: -kv[1])[:5]), "p50Ms": round(lat[n // 2]) if n else 0,
            "p95Ms": round(p95), "misses": misses, "gatePass": bool(n and rate >= 0.98 and wrong <= 1 and p95 <= 2000)}


REQUEST_FLAG = "reading-corpus-requested"
RESULT_FILE = "reading-corpus-result.json"


async def serve_ops_flag(ops_dir: str, *, call=None) -> bool:
    """Ops-file trigger (no admin login needed): when `<ops_dir>/reading-corpus-requested` exists, delete it, run the corpus inside this app and write `<ops_dir>/reading-corpus-result.json`
    (counts, outcomes, misses, latencies, verdict; no message text, no key). Returns True when it ran. Never raises."""
    import json
    flag = os.path.join(ops_dir, REQUEST_FLAG)
    if not os.path.exists(flag):
        return False
    try:
        os.remove(flag)  # consumed first: one request, one run
    except OSError:
        return False
    try:
        ev = await run(0, call=call)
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
    """Startup task: poll for the request flag for the life of the app."""
    from routes.admin_update_routes import _ops_dir
    while True:
        try:
            await serve_ops_flag(_ops_dir())
        except Exception:  # failsoft-ok: a watcher never dies on one bad pass
            pass
        await asyncio.sleep(interval_s)
