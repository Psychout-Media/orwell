#!/usr/bin/env python3
"""ORW-1289 (TC-3.1 criteria 2 and 4): run the REAL model through the reading call over the 200-message labelled corpus (tests/fixtures/orw1289_reading_corpus.json) and report accuracy, wrong
commits and added latency. Live and manual (a few cents): not a CI job.

Usage (ON the box whose app config should be used, from the app's own checkout and data directory):  cd frontend && python3 scripts/_verify_reading_corpus_live.py [--limit N]
It reaches the model exactly the way the app does: the model and endpoint are the app's own default (`default_model`, `default_endpoint_id` in its settings) and the auth headers come from the app's endpoint
record through `resolve_session_headers`. No key is read, passed, printed or written by this script, and none is taken from the environment. Writes the evidence (counts, latencies, the row numbers that
missed; no message text) to data/_reading_corpus/. Run it once: it is 200 real calls.
Gate (TC-3.1): kind and room match the label on >= 98 percent, at most 1 wrong commit per 200, p95 added latency <= 2000 ms.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRONTEND)
sys.path.insert(0, os.path.join(FRONTEND, "tests"))

GREEK = ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel"]


async def main() -> int:
    import _reading_corpus as corpus
    from src import reading_call as rc
    from src.house_rooms import HOUSE_ROOMS
    from src.llm_core import llm_tool_call_async

    from types import SimpleNamespace
    from core.database import ModelEndpoint, SessionLocal
    from src.endpoint_resolver import resolve_session_headers
    from src.settings import get_setting

    model = str(get_setting("default_model", "") or "")
    ep_id = str(get_setting("default_endpoint_id", "") or "")
    db = SessionLocal()
    try:
        ep = db.query(ModelEndpoint).filter(ModelEndpoint.id == ep_id).first() if ep_id else None
        url = str(getattr(ep, "base_url", "") or "")
    finally:
        db.close()
    if not (model and url):
        print("this app has no default model and endpoint configured: nothing to call")
        return 2
    sess = SimpleNamespace(endpoint_url=url, model=model, headers=None, owner=None)
    headers = resolve_session_headers(sess, None)  # the app's own auth resolution; never inspected here
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else 0
    roster = {f"npc:{i + 1}": f"Role {g}" for i, g in enumerate(GREEK)}
    rows = corpus.rows()[: limit or None]
    sem = asyncio.Semaphore(4)
    results: list = [None] * len(rows)

    async def one(i: int, row: dict) -> None:
        async with sem:
            t0 = time.monotonic()
            r = await rc.read(row["text"], call=llm_tool_call_async, roster=roster, rooms=list(HOUSE_ROOMS), here="living-room", url=url, model=model,
                              headers=headers, timeout_s=20.0)
            results[i] = (r, (time.monotonic() - t0) * 1000.0)

    await asyncio.gather(*(one(i, r) for i, r in enumerate(rows)))
    correct = wrong = fb = 0
    misses: list = []
    lat = sorted(ms for _, ms in results)
    for i, (row, (r, _ms)) in enumerate(zip(rows, results)):
        props = r["proposals"]
        fb += r["outcome"] != "read"
        ok = corpus.first_matches(props, row)
        correct += ok
        if not ok:
            misses.append({"row": i, "want": row["acts"][0]["kind"], "got": props[0]["kind"] if props else None, "outcome": r["outcome"]})
            if props and props[0]["kind"] in corpus.COMMITTING:
                wrong += 1
    n = len(rows)
    p95 = lat[min(n - 1, int(n * 0.95))]
    rate = correct / n
    ev = {"model": model, "n": n, "correct": correct, "rate": round(rate, 4), "wrongCommits": wrong, "fallbacks": fb, "p50Ms": round(lat[n // 2]), "p95Ms": round(p95), "misses": misses}
    out = os.path.join(FRONTEND, "data", "_reading_corpus")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + ".json"), "w", encoding="utf-8") as fh:
        json.dump(ev, fh, indent=1)
    print(json.dumps({k: v for k, v in ev.items() if k != "misses"}), f"misses={len(misses)}")
    ok = rate >= 0.98 and wrong <= 1 and p95 <= 2000
    print("GATE", "PASS" if ok else "FAIL (accuracy >= 98%, <= 1 wrong commit, p95 <= 2000 ms)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
