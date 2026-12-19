"""ORW-1274 (TC-0.15) slice 2: classify the new facts each shown reply introduced and whether the turn recorded them, from INSIDE the running app (its own utility model, endpoint and key).

Ops-file trigger, the same pattern as the reading and knowledge runs: when `<ops_dir>/newfacts-requested` exists the app deletes it, runs, and writes `<ops_dir>/newfacts-result.json`. A run does two
things, each with ONE model call per reply and no more:
  1. the labelled fixture (`tests/fixtures/orw1274_new_facts.json`: five replies with their records and hand labels): the bar is agreement on at least 90% of the 30 items
     (per reply and kind, the count introduced and the count recorded);
  2. the season's replies in `turn-records.jsonl` (`src/orwell_turn_records.py`) not yet classified (at most `ORWELL_NEWFACTS_MAX_REPLIES`, default 300, oldest first): one line each is appended to
     `newfacts.jsonl` beside the timing file, which the season report reads (`orwell_accuracy_report.newfacts_summary`).
The result holds counts, rates and reply ids only (no game text). Temperature 0."""
from __future__ import annotations

import asyncio
import json
import os
import time

from src import ops_run_status
from src import orwell_accuracy_report as acc
from src import orwell_turn_records as trec

_FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(_FRONTEND, "tests", "fixtures", "orw1274_new_facts.json")
REQUEST_FLAG = "newfacts-requested"
RESULT_FILE = "newfacts-result.json"
BAR = {"min_agreement": 0.9}
KINDS = acc.NEWFACTS_KINDS
MAX_REPLY_CHARS = 2400
MAX_FACTS = 12
MAX_RECORDS = 12

_SYSTEM = (
    "You read ONE shown reply from a reality-show game and list the NEW facts it introduces, then say whether the turn recorded each one. "
    "A new fact is one of three kinds. room-detail: a named object, or a detail of a room or place, that the reply establishes. "
    "biography: something a houseguest says about their own life or past. "
    "commitment: a promise, plan, offer or invitation, or a claim, that someone in the reply makes to or about another. "
    "Stances, opinions, sounds, moods, what someone feels or looks like, remarks about the time of day, and what the player does are not facts. "
    "RECORDED lists what the turn's recorders stored, one numbered line each. For each new fact give record: the number of a recorded line that carries that same detail, whatever its wording (one line can cover one fact; a fact is recorded when any line carries it), or null when no line does. "
    "List every new fact once, and none when there is none. Answer with JSON only: {\"facts\": [{\"kind\": ..., \"fact\": a few words, \"record\": a number or null}]}."
)


def messages(reply: str, records: list) -> list:
    rec = "\n".join("%d. %s" % (i + 1, str(r)[:240]) for i, r in enumerate(records[:MAX_RECORDS])) or "(nothing)"
    return [{"role": "system", "content": _SYSTEM}, {"role": "user", "content": "RECORDED:\n%s\n\nTHE REPLY:\n%s\n\nJSON:" % (rec, str(reply)[:MAX_REPLY_CHARS])}]


def parse(raw: str, n_records: int) -> "list | None":
    """The facts as ``[{"kind", "recorded"}]``; None when the answer is not the JSON asked for. A fact of another kind is dropped; a record number outside the list is no record."""
    if not isinstance(raw, str):
        return None
    a, b = raw.find("{"), raw.rfind("}")
    if a < 0 or b <= a:
        return None
    try:
        data = json.loads(raw[a:b + 1])
    except ValueError:
        return None
    facts = data.get("facts") if isinstance(data, dict) else None
    if not isinstance(facts, list):
        return None
    out = []
    for f in facts[:MAX_FACTS]:
        if not isinstance(f, dict) or f.get("kind") not in KINDS:
            continue
        rec = f.get("record")
        out.append({"kind": f["kind"], "recorded": isinstance(rec, int) and not isinstance(rec, bool) and 1 <= rec <= min(n_records, MAX_RECORDS)})
    return out


async def classify(reply: str, records: list, call, endpoint) -> "list | None":
    """ONE model call. ``call(url, model, messages, headers=...)`` answers text. None when the call fails or the answer is unreadable (the reply is then skipped, never counted)."""
    url, model, headers = endpoint
    try:
        raw = await call(url, model, messages(reply, records), headers=headers, temperature=0, max_tokens=600, timeout=45, call_class="utility-extraction", user="newfacts-run")
    except Exception:  # failsoft-ok: one reply's call failing skips that reply
        return None
    return parse(raw, len(records))


def agreement(rows: list, got: "dict[int, list | None]") -> dict:
    """Items: per fixture reply and kind, the count introduced and the count recorded. A reply the model could not be read for disagrees on all its items."""
    items = agree = 0
    mismatches = []
    for r in rows:
        facts = got.get(r["id"])
        for kind in KINDS:
            want_i, want_r = r["labels"][kind]
            have_i = have_r = None
            if facts is not None:
                of = [f for f in facts if f["kind"] == kind]
                have_i, have_r = len(of), sum(1 for f in of if f["recorded"])
            for what, w, h in (("introduced", want_i, have_i), ("recorded", want_r, have_r)):
                items += 1
                if w == h:
                    agree += 1
                else:
                    mismatches.append({"reply": r["id"], "kind": kind, "what": what, "want": w, "got": h})
    share = round(agree / items, 4) if items else 0.0
    return {"items": items, "agree": agree, "agreement": share, "mismatches": mismatches, "pass": bool(items) and share >= BAR["min_agreement"]}


def fixture_rows() -> list:
    with open(FIXTURE, encoding="utf-8") as fh:
        return json.load(fh)["rows"]


def pending(events: list, done: "set[str]", limit: int) -> list:
    """The season's replies still to classify: ``[(message id, ts, reply, [records])]``, oldest first, at most ``limit``."""
    recs: dict = {}
    for e in events:
        if e.get("t") == "rec" and isinstance(e.get("text"), str):
            recs.setdefault(e["m"], []).append(e["text"])
    out = []
    seen = set(done)
    for e in events:
        if e.get("t") == "reply" and e["m"] not in seen and isinstance(e.get("text"), str) and isinstance(e.get("ts"), (int, float)):
            out.append((e["m"], float(e["ts"]), e["text"], recs.get(e["m"], [])))
            seen.add(e["m"])
    return out[:max(0, limit)]


def newfacts_file() -> str:
    from src import orwell_ttfw
    return acc.newfacts_path(orwell_ttfw.jsonl_path())


def classified_ids(path: str) -> "set[str]":
    out: set = set()
    try:
        with open(path, encoding="utf-8") as fh:
            for ln in fh:
                try:
                    m = json.loads(ln).get("m")
                except ValueError:
                    continue
                if isinstance(m, str):
                    out.add(m)
    except OSError:
        pass
    return out


async def run(*, call=None, endpoint=None, events=None, out_path=None, limit=None) -> dict:
    if endpoint is None:
        from src.endpoint_resolver import resolve_endpoint
        url, model, headers = resolve_endpoint("utility")
        if not (url and model):
            return {"error": "no utility model and endpoint configured"}
        endpoint = (url, model, headers)
    if call is None:
        from src.llm_core import llm_call_async as call
    t0 = time.monotonic()
    calls = 0
    rows = fixture_rows()
    got: dict = {}
    for r in rows:
        calls += 1
        got[r["id"]] = await classify(r["reply"], r["records"], call, endpoint)
    fx = agreement(rows, got)
    out_path = out_path or newfacts_file()
    try:
        cap = int(limit if limit is not None else (os.environ.get("ORWELL_NEWFACTS_MAX_REPLIES") or 300))
    except ValueError:
        cap = 300
    evs = trec.read() if events is None else events
    todo = pending(evs, classified_ids(out_path), cap)
    done = unread = introduced = recorded = 0
    lines = []
    for mid, ts, text, records in todo:
        calls += 1
        facts = await classify(text, records, call, endpoint)
        if facts is None:
            unread += 1
            continue
        done += 1
        introduced += len(facts)
        recorded += sum(1 for f in facts if f["recorded"])
        lines.append(json.dumps({"ts": ts, "m": mid, "facts": facts, "reply": text, "records": records}, ensure_ascii=False) + "\n")
    if lines:
        with open(out_path, "a", encoding="utf-8") as fh:
            fh.writelines(lines)
    return {"model": endpoint[1], "seconds": round(time.monotonic() - t0, 1), "modelCalls": calls, "bar": BAR, "fixture": fx,
            "season": {"classified": done, "unreadable": unread, "stillPending": len(pending(evs, classified_ids(out_path), 10 ** 9)),
                       "introduced": introduced, "recorded": recorded, "share": round(recorded / introduced, 3) if introduced else None},
            "pass": fx["pass"]}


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
