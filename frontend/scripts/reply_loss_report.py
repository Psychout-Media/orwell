#!/usr/bin/env python3
"""ORW-1366 (with ORW-1208): the nightly reply-loss report. READ-ONLY; AGGREGATES ONLY.

For each assistant reply in a time window it compares three things the box already keeps:
  * the MODEL's text: the narrator's model calls (callClass "narration", or before ORW-1225 an unclassed streamed call with tools) of the reply's owner between the player's message and the stored reply (data/llm-io.jsonl), think blocks removed;
  * the STORED text: the reply row in app.db (chat_messages.content);
  * the RELOADED text: what a reload paints from the row's metadata.round_texts (the rounds joined by a blank line, think blocks removed), compared whitespace-insensitively;
and the turn's cut ledger (data/orwell_sync_ledger.json, ORW-1259: rule -> [cuts, characters]).

It prints ONE JSON object of counts and character totals: replies seen, replies with a model text, replies whose stored text lost model sentences, characters lost,
characters a cut-ledger line accounts for, characters nothing accounts for, the per-rule ledger totals, and stored-vs-reloaded mismatches. It NEVER prints, logs or
writes any message text, name or id; it never reads settings, keys or environment files; it opens app.db read-only (sqlite URI mode=ro) and reads the two other files.
Run it on a copy of the data directory, or on the live files (it never writes).

  python3 frontend/scripts/reply_loss_report.py --db data/app.db --llm-io data/llm-io.jsonl --ledger data/orwell_sync_ledger.json [--since 2026-12-01T00:00] [--until ...]
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sqlite3
import sys
from bisect import bisect_left, bisect_right

_REFUSED_NAMES = {"settings.json", ".env", "secrets.json", "credentials.json"}
_THINK = re.compile(r"<think\b[^>]*>.*?(?:</think>|$)", re.S | re.I)
_SENT = re.compile(r"[^.!?\n]+[.!?]*")
SLACK_MS = 10_000  # a narration call that completes just after the row was saved still belongs to it


def _guard_path(p: str) -> str:
    base = os.path.basename(p or "")
    if base.lower() in _REFUSED_NAMES or base.lower().endswith((".key", ".pem")):
        raise SystemExit(f"refused: {base} is a settings or key file; this report never reads those")
    return p


def narration(text) -> str:
    """The narration of a text: think blocks removed (closed ones, and an unclosed one to the end)."""
    return _THINK.sub("", text) if isinstance(text, str) else ""


def norm(text: str) -> str:
    return " ".join((text or "").split())


def sentences(text: str) -> list:
    return [s for s in (norm(m.group(0)) for m in _SENT.finditer(text or "")) if len(s) >= 3]


def round_join(rounds) -> str:
    parts = [narration(t).strip() for t in rounds if isinstance(t, str)]
    return "\n\n".join(p for p in parts if p)


def _ms(ts) -> int | None:
    if ts is None:
        return None
    if isinstance(ts, (int, float)):
        return int(ts)
    try:
        d = _dt.datetime.fromisoformat(str(ts).replace("Z", ""))
    except ValueError:
        return None
    return int(d.replace(tzinfo=_dt.timezone.utc).timestamp() * 1000)


def is_narration_call(r: dict) -> str | None:
    """How a trace record is a narrator call, or None. Since ORW-1225 (merged 2026-12-02) the narrator's records carry callClass "narration";
    older records carry no class at all, and there the narrator's call is the one STREAMED call that offers the model tools (cast authoring
    also streams, but with no tools; every non-streamed call is kind "call")."""
    cc = r.get("callClass")
    if cc == "narration":
        return "classed"
    if cc is None and r.get("kind") == "stream" and ((r.get("request") or {}).get("tools")):
        return "unclassedStream"
    return None


def load_model_calls(path: str, since: int | None, until: int | None, diag: dict | None = None) -> dict:
    """owner -> sorted [(ts, narration text)] of the narrator calls that answered with text. `diag` gets counts only."""
    out: dict = {}
    d = diag if diag is not None else {}
    with open(_guard_path(path), encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            ts = _ms(r.get("ts"))
            if ts is None or (since and ts < since - 3_600_000) or (until and ts > until + 3_600_000):
                continue
            d["traceRecordsInWindow"] = d.get("traceRecordsInWindow", 0) + 1
            how = is_narration_call(r)
            if not how or not r.get("ok"):
                continue
            txt = narration(((r.get("response") or {}).get("text")) or "")
            if txt.strip():
                d["narratorCallsWithText"] = d.get("narratorCallsWithText", 0) + 1
                d["narratorCallsBy"] = {**d.get("narratorCallsBy", {}), how: d.get("narratorCallsBy", {}).get(how, 0) + 1}
                if r.get("user") is None:
                    d["narratorCallsWithoutUser"] = d.get("narratorCallsWithoutUser", 0) + 1
                out.setdefault(str(r.get("user")), []).append((ts, txt))
    for v in out.values():
        v.sort(key=lambda x: x[0])
    return out


def load_ledger(path: str | None) -> dict:
    """session -> sorted [(ts, {rule: chars})] of the turn rows that carry a cut ledger."""
    if not path or not os.path.exists(path):
        return {}
    with open(_guard_path(path), encoding="utf-8") as f:
        data = json.load(f)
    out: dict = {}
    for rows in (data.values() if isinstance(data, dict) else []):
        for e in rows if isinstance(rows, list) else []:
            if not isinstance(e, dict) or not e.get("session"):
                continue
            led = e.get("cutLedger") or {}
            chars = {str(k): int(v[1]) for k, v in led.items() if isinstance(v, (list, tuple)) and len(v) >= 2 and isinstance(v[1], (int, float))}
            out.setdefault(str(e["session"]), []).append((int(e.get("ts") or 0), chars))
    for v in out.values():
        v.sort(key=lambda x: x[0])
    return out


def iter_replies(db: str, llm_io: str, since: str | None = None, until: str | None = None, diag: dict | None = None):
    """Yield, per assistant reply in the window: {"session", "start", "ts", "stored", "rounds", "owner", "model"} (model: the narrator texts that answered it, [] when none).
    In memory only; `diag` gets the join's counts (`join` block of `report`)."""
    s_ms, u_ms = _ms(since), _ms(until)
    d = diag if diag is not None else {}
    calls = load_model_calls(llm_io, s_ms, u_ms, d)
    con = sqlite3.connect(f"file:{_guard_path(db)}?mode=ro", uri=True)
    try:
        owners = {sid: own for sid, own in con.execute("SELECT id, owner FROM sessions")}
        rows = con.execute("SELECT session_id, role, content, metadata, timestamp FROM chat_messages ORDER BY session_id, COALESCE(seq, 0), timestamp").fetchall()
    finally:
        con.close()
    for k in ("replyOwners", "replyOwnersWithNarratorCalls", "repliesWithNoOwner"):
        d.setdefault(k, 0)
    reply_owners: set = set()
    last_user_ts: dict = {}
    for sid, role, content, meta, ts in rows:
        t = _ms(ts)
        if role == "user":
            last_user_ts[sid] = t
            continue
        if role != "assistant" or t is None or (s_ms and t < s_ms) or (u_ms and t > u_ms):
            continue
        try:
            md = json.loads(meta) if meta else {}
        except ValueError:
            md = {}
        rounds = md.get("round_texts") if isinstance(md, dict) else None
        start = last_user_ts.get(sid) or (t - 600_000)
        own = owners.get(sid)
        if own is None:
            d["repliesWithNoOwner"] += 1
        elif own not in reply_owners:
            reply_owners.add(own)
            d["replyOwners"] += 1
            if str(own) in calls:
                d["replyOwnersWithNarratorCalls"] += 1
        mine = calls.get(str(own), [])
        keys = [c[0] for c in mine]
        model = [c[1] for c in mine[bisect_right(keys, start):bisect_right(keys, t + SLACK_MS)]]
        yield {"session": sid, "start": start, "ts": t, "stored": narration(content or ""), "rounds": rounds if isinstance(rounds, list) else None, "owner": own, "model": model}


def lost_chars(model_texts, have_text: str) -> int:
    """Characters of the model's sentences (3+ characters, whitespace-normalised) that do not appear in `have_text`."""
    have = norm(have_text)
    return sum(len(s) for s in sentences("\n".join(model_texts)) if s not in have)


def report(db: str, llm_io: str, ledger: str | None = None, since: str | None = None, until: str | None = None) -> dict:
    turns = load_ledger(ledger)
    out = {"replies": 0, "withModelText": 0, "repliesLosingText": 0, "charsLost": 0, "charsCoveredByLedger": 0, "charsUnexplained": 0,
           "repliesUnexplained": 0, "ledgerCharsByRule": {}, "storedVsReloadMismatch": 0, "repliesWithRounds": 0,
           # the join's own health, counts only: so a run that matches nothing says WHY (no narrator calls? none for these owners?)
           "join": {"traceRecordsInWindow": 0, "narratorCallsWithText": 0, "narratorCallsBy": {}, "narratorCallsWithoutUser": 0,
                    "replyOwners": 0, "replyOwnersWithNarratorCalls": 0, "repliesWithNoOwner": 0}}
    for r in iter_replies(db, llm_io, since, until, out["join"]):
        out["replies"] += 1
        stored, rounds, start, t = r["stored"], r["rounds"], r["start"], r["ts"]
        if rounds is not None:
            out["repliesWithRounds"] += 1
            if norm(round_join(rounds)) != norm(stored):
                out["storedVsReloadMismatch"] += 1
        if not r["model"]:
            continue
        out["withModelText"] += 1
        lost = lost_chars(r["model"], stored)
        led_rows = turns.get(str(r["session"]), [])
        lk = [x[0] for x in led_rows]
        ledger_chars = 0
        for _, chars in led_rows[bisect_left(lk, start):bisect_right(lk, t + SLACK_MS)]:
            for rule, n in chars.items():
                ledger_chars += n
                out["ledgerCharsByRule"][rule] = out["ledgerCharsByRule"].get(rule, 0) + n
        if lost:
            out["repliesLosingText"] += 1
            out["charsLost"] += lost
            covered = min(lost, ledger_chars)
            out["charsCoveredByLedger"] += covered
            if lost > covered:
                out["charsUnexplained"] += lost - covered
                out["repliesUnexplained"] += 1
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", required=True)
    ap.add_argument("--llm-io", required=True)
    ap.add_argument("--ledger")
    ap.add_argument("--since")
    ap.add_argument("--until")
    a = ap.parse_args(argv)
    print("REPLYLOSS " + json.dumps(report(a.db, a.llm_io, a.ledger, a.since, a.until), sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
