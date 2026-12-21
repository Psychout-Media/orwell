#!/usr/bin/env python3
"""ORW-1299 and the played-season gates: ONE read of a played season, ONE report.

Reads, never writes game state: the front end's sync ledger (the season's turn rows), the first-word timing file, the model-call archive (token curve and cache hit), and
optionally the nightly what-fired report (a JSON file), the front end log (one-check timings, loop-lag lines, look-check counts) and a card list. The token ledger and its roll-up are read from the data dir. Standard library plus the accuracy report module (imported by path, as the doctor does).
Counts and rates only: no text, no names, no orientation values. A card with no number here says "hand check" and keeps its own text.

    python3 scripts/live-run/l3_read.py --fe-data DIR [--ttfw FILE] [--llm-io FILE] [--what-fired FILE] [--fe-log FILE] [--cards FILE] [--session ID] --out DIR

Exit 0 when every measured gate passes (hand checks are listed, never failed), 1 when any measured gate fails, 2 when there is nothing to read.
Writes ``l3-report.md`` and ``l3-report.json`` into ``--out``.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
ACC_PATH = os.path.join(HERE, "..", "..", "frontend", "src", "orwell_accuracy_report.py")

MIN_READ_TURNS = 100          # a 1% gate reads nothing under about 100 read turns (ORW-1299)
PRESENCE_WALL_MAX = 0.05      # ORW-1288 (a): check-caught unauthorised presence under 5% of turns
REDO_MAX = 0.05               # ORW-1306 / ORW-1249: replies written twice under 5%
HELD_MAX = 0.02               # ORW-1021: held per turn under the 2% alert
NEWFACTS_MIN = 0.95           # ORW-1274
VOICED_MIN = 0.95             # ORW-1273 / ORW-1286
TTFW_P50_MAX_MS = 7000        # ORW-1246/1249/1251: first word about 7 s
BRIDGE_P50_MAX_MS = 8000      # ORW-910: the 8 s bar on the player's wait
CACHE_HIT_MIN = 0.90          # ORW-555
TOKEN_CURVE_MAX_GROWTH = 1.25  # ORW-1491: the last tenth of calls against the first, after the 60-row trim
WAIT_P50_BASELINE_MS = 8600   # ORW-1561: the 12-08 reply wait median
TOAST_WAIT_BASELINE_MS = 21000  # ORW-1561: the 12-08 wait on toast turns
MIN_WAIT_TURNS = 30           # a median over fewer timed turns is not read (ORW-1561)
MIN_TOAST_TURNS = 5           # ORW-1561: the toast-turn gate is n/a under 5 matched toast turns (Coordinator ruling 12-17)
CHECK_P95_MAX_MS = 1500       # ORW-1536: the bar is p95 check_ms <= 1500 ms (Coordinator ruling 12-17); rewrite_ms is reported only
MIN_RATE_TURNS = 50           # the held-per-turn floor the ledger itself uses (ORW-1531)
PAUSE_MAX = 0.02              # ORW-1531: pause turns under the 2% alert
CACHE_BASELINE = {"faith": 0.142, "condense": 0.0}  # ORW-1590: the 12-08 hit rates (14.2% and 0%)
MIN_SITE_CALLS = 20
TOKEN_REPORT_TOLERANCE = 0.05  # ORW-554: the report within 5% of the provider's counts
LOOKS_FAILED_MAX, LOOKS_FALLBACK_MAX = 5, 3  # ORW-1215: look-check failures under 5, fallbacks under 3 for a cast of 15
COMMIT_SAMPLE_MAX = 200       # ORW-1300 criterion 3: a hand review of all commits, or of 200 when there are more
WRONG_COMMIT_MAX = 1.0 / 200  # ... at most 1 wrong in 200
COMMIT_REVIEW_FILE = "commit-review.json"  # hand-filled by the reviewer: {"reviewed": M, "wrong": W}
TC015_MIN = 0.95              # ORW-1250 / 1311 / 1312 / 1313 / 1314: each class's share of recorded facts kept
# The deciding calls (forced tool choice or temperature 0), by the call-site name the model-call archive carries (ORW-1248 / 1672: every one goes out at temperature 0).
DECIDING_SITES = ("reading-call", "reading-confirm", "plan-commit", "act-first", "toasts-shown", "canon-judge", "persona-judge", "narration-time-judge",
                  "speech-clock-judge", "texture-recorder", "faithfulness", "room-canon", "open-ledger")
LOOP_LAG_FRAMES = ("setting_room_conflict", "_connect_stdio")  # ORW-1493


def _presence_read():
    """ORW-1288: the run reader beside this script, loaded by path (this file may itself be loaded by path)."""
    spec = importlib.util.spec_from_file_location("presence_read", os.path.join(HERE, "presence_read.py"))
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def _load_acc():
    spec = importlib.util.spec_from_file_location("orwell_accuracy_report", ACC_PATH)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def _gate(card: str, name: str, ok: bool | None, value: str, bar: str) -> dict:
    """ok None = not measurable from this data (said so, never a pass)."""
    return {"card": card, "gate": name, "status": "n/a" if ok is None else ("pass" if ok else "FAIL"), "value": value, "bar": bar}


def _pct(x: float | None) -> str:
    return "n/a" if x is None else "%.1f%%" % (x * 100)


def season_rows(data: Any, session: str | None) -> list:
    """Every ledger row of the season (the ledger is keyed by user; one dev account is expected). ``session`` narrows to one game session."""
    rows: list = []
    if isinstance(data, dict):
        for bucket in data.values():
            if isinstance(bucket, list):
                rows += [e for e in bucket if isinstance(e, dict)]
    elif isinstance(data, list):
        rows = [e for e in data if isinstance(e, dict)]
    if session:
        rows = [e for e in rows if str(e.get("session") or "") == session]
    rows.sort(key=lambda e: e.get("ts") if isinstance(e.get("ts"), (int, float)) else 0)
    return rows


def _counter_total(rows: list, name: str) -> int:
    t = 0
    for e in rows:
        c = e.get("counters")
        if isinstance(c, dict) and isinstance(c.get(name), int) and not isinstance(c.get(name), bool):
            t += c[name]
    return t


def _belt_total(rows: list, name: str) -> int:
    t = 0
    for e in rows:
        b = e.get("beltsFired")
        if isinstance(b, dict) and isinstance(b.get(name), int) and not isinstance(b.get(name), bool):
            t += b[name]
    return t


def _counters_like(rows: list, pattern: str) -> dict[str, int]:
    rx = re.compile(pattern)
    out: dict[str, int] = {}
    for e in rows:
        c = e.get("counters")
        if isinstance(c, dict):
            for k, v in c.items():
                if rx.search(str(k)) and isinstance(v, int) and not isinstance(v, bool):
                    out[str(k)] = out.get(str(k), 0) + v
    return dict(sorted(out.items()))


def ledger_gates(r: dict, rows: list) -> list[dict]:
    n = r["turns"]
    g: list[dict] = []
    # ORW-1299: the shadow miss rate per extractor
    st = r["shadowTurns"]
    if not r["shadowMiss"] and not st:
        g.append(_gate("ORW-1299", "shadow extractors read", None, "no shadowed turn in the ledger", "shadow on, >= %d read turns" % MIN_READ_TURNS))
    else:
        g.append(_gate("ORW-1299", "shadow read turns", st >= MIN_READ_TURNS, str(st), ">= %d" % MIN_READ_TURNS))
        for name, v in sorted(r["shadowMiss"].items()):
            g.append(_gate("ORW-1299", "shadow miss: " + name, v["rate"] is not None and v["rate"] < 0.01, "%s of %d (%s)" % (v["turns"], st, _pct(v["rate"])), "< 1%"))
        failed = _counter_total(rows, "shadow-failed")
        g.append(_gate("ORW-1299", "shadow reads that failed (trust)", None, "%d of %d (a high share means the miss rate is not trustworthy)" % (failed, st), "report"))
    # ORW-1306 / TC-0.12
    g.append(_gate("ORW-1306", "sentences cut from shown replies (TC-0.12)", r["sentencesCut"] == 0, str(r["sentencesCut"]), "0"))
    g.append(_gate("ORW-1306", "replies written twice", r["redoRate"] is not None and r["redoRate"] < REDO_MAX, "%d of %d (%s)" % (r["redoTurns"], n, _pct(r["redoRate"])), "< 5%"))
    g.append(_gate("ORW-1303", "sentences deleted (TC-0.12)", r["sentencesCut"] == 0, str(r["sentencesCut"]), "0"))
    # ORW-1310 overseer, ORW-1309 judge
    ov = {k: v for k, v in r["overseerWouldPull"].items() if v}
    g.append(_gate("ORW-1310", "levers the overseer would have pulled", not ov, "none" if not ov else ", ".join("%s %d" % kv for kv in sorted(ov.items())), "0 each"))
    ju = {k: v for k, v in r["judgeUncaught"].items() if v}
    g.append(_gate("ORW-1309", "judge slips the one check did not also find", not ju, "none" if not ju else ", ".join("%s %d" % kv for kv in sorted(ju.items())) + " (hand-review each)", "0 after review"))
    # ORW-1288 (a)
    pw, am = _belt_total(rows, "presence-wall"), _belt_total(rows, "auto-move-npc")
    g.append(_gate("ORW-1288", "presence-wall belt fires over turns", n >= 40 and pw / n < PRESENCE_WALL_MAX, "%d of %d (%s)" % (pw, n, _pct(pw / n if n else None)), "< 5%, >= 40 turns"))
    g.append(_gate("ORW-1288", "auto-move-npc belt", am == 0, str(am) + " (the belt was removed in #4355, so 0 by construction; the live movers are read from the log)", "0"))
    # accuracy readouts (1246/1247/1249/1250/1251/1270/1271/1272/1273/1275/1279)
    g.append(_gate("ORW-1270", "shown replies that contradicted a closed fact", r["contradictionsShown"] == 0 if isinstance(r["contradictionsShown"], int) else None, str(r["contradictionsShown"]), "0"))
    g.append(_gate("ORW-1272", "out-of-sync turns", r["desyncTurns"] == 0, str(r["desyncTurns"]), "0"))
    g.append(_gate("ORW-1279", "out-of-sync turns from who-is-in-the-room", r["desyncTurns"] == 0, str(r["desyncTurns"]), "0 (the ledger does not split by cause)"))
    g.append(newfacts_gate(r))
    vr = r["voicedRate"]
    g.append(_gate("ORW-1273", "in-room engine events voiced the same turn", vr >= VOICED_MIN if isinstance(vr, (int, float)) else None, "%s of %d events" % (vr, r["voicedEventsHanded"]), ">= 95%"))
    g.append(_gate("ORW-1275", "check-caused rewrites", r["redoRate"] is not None and r["redoRate"] < REDO_MAX, _pct(r["redoRate"]), "< 5% of turns"))
    # ORW-1297 forced advances, ORW-1294 promise records, ORW-1021 held rate
    fa = _belt_total(rows, "forced-advance")
    g.append(_gate("ORW-1297", "forced advances per season", fa == 0, str(fa), "0"))
    pr = _counters_like(rows, r"^promise")
    g.append(_gate("ORW-1294", "promise records from extraction", None if not pr else sum(v for k, v in pr.items() if "extract" in k) == 0, ", ".join("%s %d" % kv for kv in pr.items()) or "no promise counter in the ledger", "0 from extraction"))
    held = _counters_like(rows, r"^(held|reply-held)")
    ht = sum(held.values())
    g.append(_gate("ORW-1021", "held per turn", None if not n else ht / n < HELD_MAX, "%d of %d (%s)" % (ht, n, _pct(ht / n if n else None)), "< 2%"))
    # timing
    p50, p95 = r.get("ttfwSeasonP50Ms"), r.get("ttfwSeasonP95Ms")
    g.append(_gate("ORW-1246", "first word, season p50", None if p50 is None else p50 <= TTFW_P50_MAX_MS, "%s ms (n %s)" % (p50, r.get("ttfwSeasonN")), "about 7000 ms"))
    w50, w90 = r.get("wholeReplySeasonP50Ms"), r.get("wholeReplySeasonP90Ms")
    g.append(_gate("ORW-1276", "message to whole reply, p50 and p90", None, "p50 %s ms, p90 %s ms (n %s)" % (w50, w90, r.get("wholeReplySeasonN")), "report; target set from this read"))
    g.append(_gate("ORW-910", "player wait, median", None if w50 is None else w50 <= BRIDGE_P50_MAX_MS, "%s ms" % w50, "<= 8000 ms"))
    g.append(_gate("ORW-1649", "turn time with the single reading call", None, "p50 %s ms, p90 %s ms; reading calls %d, p95 %s ms, fallbacks %s" % (w50, w90, r["readingCalls"], r["readingP95Ms"], _pct(r["readingFallbackRate"])), "compare with the card's before figure"))
    return g


def llm_io_gates(path: str | None) -> list[dict]:
    """ORW-555 cache hit rate and ORW-1491 token curve, from the model-call archive (counts only; no text is read out)."""
    if not path or not os.path.exists(path):
        return [_gate("ORW-555", "prompt cache hit rate", None, "no model-call archive given", ">= 90%"), _gate("ORW-1491", "narration input tokens, last tenth vs first", None, "no model-call archive given", "<= %.2fx" % TOKEN_CURVE_MAX_GROWTH)]
    ins: list[int] = []
    cached = total = 0
    with open(path, "rb") as f:
        for line in f:
            try:
                j = json.loads(line)
            except ValueError:
                continue
            u = j.get("usage") if isinstance(j, dict) else None
            if not isinstance(u, dict):
                continue
            i = u.get("input_tokens", u.get("prompt_tokens"))
            if not isinstance(i, int) or isinstance(i, bool) or i <= 0:
                continue
            ct = (u.get("prompt_tokens_details") or {}).get("cached_tokens", u.get("cached_tokens", u.get("cache_read_input_tokens")))
            ins.append(i)
            total += i
            cached += ct if isinstance(ct, int) and not isinstance(ct, bool) else 0
    if len(ins) < 20:
        return [_gate("ORW-555", "prompt cache hit rate", None, "%d model calls with usage" % len(ins), ">= 90%"), _gate("ORW-1491", "narration input tokens, last tenth vs first", None, "%d model calls with usage" % len(ins), "needs 100+")]
    k = max(1, len(ins) // 10)
    first, last = sum(ins[:k]) / k, sum(ins[-k:]) / k
    hit = cached / total if total else None
    return [_gate("ORW-555", "prompt cache hit rate", None if not cached and not total else (hit or 0) >= CACHE_HIT_MIN, _pct(hit) + " of %d calls" % len(ins), ">= 90% (a one-day read; narrow the archive to a day)"),
            _gate("ORW-1491", "narration input tokens, last tenth vs first", last <= first * TOKEN_CURVE_MAX_GROWTH, "first tenth %d, last tenth %d (%.2fx) over %d calls" % (first, last, last / first if first else 0, len(ins)), "<= %.2fx, flat after the 60-row trim" % TOKEN_CURVE_MAX_GROWTH)]


def _pctile(vals: list, q: float) -> int | None:
    """Nearest-rank like the accuracy report: sorted[int(n*q)] (the median is sorted[n//2])."""
    if not vals:
        return None
    v = sorted(vals)
    return int(v[min(len(v) - 1, int(len(v) * q))])


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _read_jsonl(path: str | None) -> list[dict]:
    out: list[dict] = []
    if not path or not os.path.exists(path):
        return out
    with open(path, "rb") as f:
        for line in f:
            try:
                j = json.loads(line)
            except ValueError:
                continue
            if isinstance(j, dict):
                out.append(j)
    return out


def _sid(session: Any) -> str:
    """The timing file's session key: the first ten hex of the SHA-1 of the session id (orwell_ttfw._hash)."""
    return hashlib.sha1(str(session).encode("utf-8", "replace")).hexdigest()[:10]


def wait_gates(rows: list, ttfw_path: str | None) -> list[dict]:
    """ORW-1561: the reply wait counted from the player's message (``whole_ms``; #4211 adds the earlier part as ``pre_ms``), median over the season and over toast turns, against the 12-08
    baseline (8.6 s, 21 s on toast turns). A toast turn is a ledger row with a ``premiere-arrival-*`` belt (the scheduled arrival/toast flow); its timing line is the same session's line stamped
    nearest to the row (within 2 minutes). Counts and milliseconds only."""
    bar1 = "median <= %d ms (12-08 baseline), >= %d timed turns" % (WAIT_P50_BASELINE_MS, MIN_WAIT_TURNS)
    bar2 = "median <= %d ms (12-08 baseline), >= %d toast turns" % (TOAST_WAIT_BASELINE_MS, MIN_TOAST_TURNS)
    lines = [d for d in _read_jsonl(ttfw_path) if _num(d.get("whole_ms")) and _num(d.get("ts"))]
    stamps = [e["ts"] for e in rows if _num(e.get("ts"))]
    if stamps:
        lo, hi = min(stamps) / 1000.0 - 60, max(stamps) / 1000.0 + 60
        lines = [d for d in lines if lo <= d["ts"] <= hi]
    if not lines:
        why = "no timing file" if not ttfw_path or not os.path.exists(ttfw_path) else "no timed turn inside the season's window"
        return [_gate("ORW-1561", "reply wait from the message, median", None, why, bar1), _gate("ORW-1561", "reply wait on toast turns, median", None, why, bar2)]
    with_pre = sum(1 for d in lines if _num(d.get("pre_ms")))
    if not with_pre:
        why = "%d timed turns but none carries pre_ms: the file predates #4211 (the clock starts at the narrator, not at the message)" % len(lines)
        return [_gate("ORW-1561", "reply wait from the message, median", None, why, bar1), _gate("ORW-1561", "reply wait on toast turns, median", None, why, bar2)]
    waits = [int(d["whole_ms"]) for d in lines]
    p50 = _pctile(waits, 0.5)
    g = [_gate("ORW-1561", "reply wait from the message, median", len(waits) >= MIN_WAIT_TURNS and p50 <= WAIT_P50_BASELINE_MS,
               "p50 %s ms, p95 %s ms over %d timed turns (%d with pre_ms)" % (p50, _pctile(waits, 0.95), len(waits), with_pre), bar1)]
    toast_rows = [e for e in rows if isinstance(e.get("beltsFired"), dict) and any(str(k).startswith("premiere-arrival-") for k in e["beltsFired"]) and _num(e.get("ts"))]
    used: set = set()
    toast_waits: list[int] = []
    for e in toast_rows:
        sid, best, bi = _sid(e.get("session")), None, None
        for i, d in enumerate(lines):
            if i in used or d.get("sid") != sid:
                continue
            dist = abs(d["ts"] - e["ts"] / 1000.0)
            if dist <= 120 and (best is None or dist < best):
                best, bi = dist, i
        if bi is not None:
            used.add(bi)
            toast_waits.append(int(lines[bi]["whole_ms"]))
    if not toast_rows:
        g.append(_gate("ORW-1561", "reply wait on toast turns, median", None, "no toast turn in the ledger (no premiere-arrival belt row)", bar2))
    else:
        tp = _pctile(toast_waits, 0.5)
        g.append(_gate("ORW-1561", "reply wait on toast turns, median", None if len(toast_waits) < MIN_TOAST_TURNS else tp <= TOAST_WAIT_BASELINE_MS,
                       "p50 %s ms, max %s ms over %d MATCHED toast turns (of %d ledger toast rows; n/a under %d matched)" % (tp, max(toast_waits) if toast_waits else None, len(toast_waits), len(toast_rows), MIN_TOAST_TURNS), bar2))
    return g


def token_ledger_gates(fe_data: str, llm_io: str | None) -> list[dict]:
    """ORW-1590 (cache hits at the faithfulness check and the day condenser) and ORW-554 (the cost report against the provider's own counts), from the token ledger and its roll-up."""
    bar90 = "above the 12-08 figure (faithfulness check 14.2%, day condenser 0%); the card names no higher target"
    lp = os.path.join(fe_data, "orwell_token_ledger.json")
    ledger = []
    if os.path.exists(lp):
        try:
            d = json.load(open(lp))
            for b in (d.values() if isinstance(d, dict) else []):
                ledger += [e for e in b if isinstance(e, dict)] if isinstance(b, list) else []
        except (OSError, ValueError):
            ledger = []
    out: list[dict] = []
    for key, label in (("faith", "faithfulness check"), ("condense", "day condenser")):
        es = [e for e in ledger if key in str(e.get("callSite") or "")]
        calls = sum(e["calls"] if _num(e.get("calls")) else 1 for e in es)
        inp = sum(e["inputTokens"] for e in es if _num(e.get("inputTokens")))
        hit = sum(e["cachedTokens"] for e in es if _num(e.get("cachedTokens")))
        name = "cache hit rate: " + label
        if not ledger:
            out.append(_gate("ORW-1590", name, None, "no token ledger in the front-end data dir", bar90))
        elif calls < MIN_SITE_CALLS or inp <= 0:
            out.append(_gate("ORW-1590", name, None, "%d calls recorded at this site (needs %d+)" % (calls, MIN_SITE_CALLS), bar90))
        else:
            rate = hit / inp
            out.append(_gate("ORW-1590", name, rate > CACHE_BASELINE[key], "%s of %d input tokens over %d calls (for information: ORW-555 asks 90%%)" % (_pct(rate), inp, calls), bar90))
    # ORW-554: top five call sites by input, and the report's input total against the provider's counts as the model-call archive recorded them
    roll_path = os.path.join(fe_data, "orwell_token_ledger_rollup.json")
    sites: dict[str, list[int]] = {}
    total_in = 0
    try:
        roll = json.load(open(roll_path)) if os.path.exists(roll_path) else {}
    except (OSError, ValueError):
        roll = {}
    for u in (roll.values() if isinstance(roll, dict) else []):
        daily = u.get("daily") if isinstance(u, dict) else None
        for day in (daily.values() if isinstance(daily, dict) else []):
            for rk, row in (day.items() if isinstance(day, dict) else []):
                if isinstance(row, dict):
                    site = str(rk).split("|")[0]
                    a = sites.setdefault(site, [0, 0])
                    a[0] += row["inputTokens"] if _num(row.get("inputTokens")) else 0
                    a[1] += row["cacheHitTokens"] if _num(row.get("cacheHitTokens")) else 0
                    total_in += row["inputTokens"] if _num(row.get("inputTokens")) else 0
    bar_top = "top five call sites named with their hit rates (one real day)"
    if not sites:
        out.append(_gate("ORW-554", "top five call sites and hit rates", None, "no token roll-up in the front-end data dir", bar_top))
    else:
        top = sorted(sites.items(), key=lambda kv: -kv[1][0])[:5]
        out.append(_gate("ORW-554", "top five call sites and hit rates", True if len(top) >= 5 else None, "; ".join("%s %s of %d" % (k, _pct(v[1] / v[0] if v[0] else None), v[0]) for k, v in top), bar_top))
    bar_prov = "report within 5% of the provider's counts (here: the model-call archive's usage, summed)"
    prov = 0
    n_prov = 0
    if llm_io and os.path.exists(llm_io):
        for j in _read_jsonl(llm_io):
            u = j.get("usage")
            if isinstance(u, dict):
                i = u.get("input_tokens", u.get("prompt_tokens"))
                if _num(i) and i > 0:
                    prov += int(i)
                    n_prov += 1
    if not sites or n_prov < MIN_SITE_CALLS:
        out.append(_gate("ORW-554", "report input tokens against provider counts", None, "%d archived calls with usage, %d tokens in the roll-up" % (n_prov, total_in), bar_prov))
    else:
        dev = abs(total_in - prov) / prov
        out.append(_gate("ORW-554", "report input tokens against provider counts", dev <= TOKEN_REPORT_TOLERANCE, "report %d vs archive %d input tokens (%.1f%% apart) over %d archived calls" % (total_in, prov, dev * 100, n_prov), bar_prov))
    return out


ONE_CHECK_RX = re.compile(r"\[one-check\] findings=(\d+) rules=\S* rewrite=(\d+) result=(\w+) check_ms=(\d+) rewrite_ms=(\d+)")


def log_gates(path: str | None, r: dict, rows: list) -> list[dict]:
    """Numbers that only the front end's log carries: the one check's ``check_ms`` / ``rewrite_ms`` (ORW-1536) and its rewrite rate (ORW-1531), ``[loop-lag]`` stalls by frame (ORW-1493), and the
    casting look-check counts (ORW-1215/1389). Counts and milliseconds only: no log text is kept."""
    n = r["turns"]
    cards = (("ORW-1536", "check_ms and rewrite_ms"), ("ORW-1531", "rewrites under 5% of turns"), ("ORW-1493", "loop-lag lines from the two frames"), ("ORW-1215", "look-check failures and fallbacks"))
    if not path or not os.path.exists(path):
        return [_gate(c, g, None, "no front-end log given (--fe-log)", "see card") for c, g in cards] + [_gate("ORW-1531", "a played rewrite returns the whole reply", None, "no front-end log given (--fe-log)", "see card")]
    check, rew, results, lag_all, lag_hit, looks_failed, looks_fb, turn_lines, cast_lines = [], [], [], 0, 0, 0, 0, 0, 0
    with open(path, "r", errors="replace") as f:
        for line in f:
            if "[one-check]" in line:
                m = ONE_CHECK_RX.search(line)
                if m:
                    check.append(int(m.group(4)))
                    results.append(m.group(3))
                    if int(m.group(2)):
                        rew.append(int(m.group(5)))
            elif "[loop-lag]" in line:
                lag_all += 1
                lag_hit += any(fr in line for fr in LOOP_LAG_FRAMES)
            if "[orwell]" in line:
                turn_lines += 1
            if "[cast-authoring]" in line:
                cast_lines += 1
            if "look check failed" in line:
                looks_failed += 1
            if "look-fallback" in line:
                looks_fb += 1
    out: list[dict] = []
    try:   # ORW-1288: the presence-wall share of checked replies, the shown count and the movers by kind, from the same log
        presence_read = _presence_read()
        pr = presence_read.read(path)
        out.append(_gate("ORW-1288", "presence-wall in checked replies, shown, movers", pr["pass"], presence_read.line(pr), "< 5%% of >= %d checked replies, 0 shown" % presence_read.MIN_CHECKED))
    except OSError:
        out.append(_gate("ORW-1288", "presence-wall in checked replies, shown, movers", None, "the front-end log could not be read", "< 5%, 0 shown"))
    bar36 = "report only (rewrite_ms has no bar)"
    if not check:
        out.append(_gate("ORW-1536", "check_ms and rewrite_ms", None, "no [one-check] line in the log", bar36))
    else:
        out.append(_gate("ORW-1536", "check_ms p50, p95, max", _pctile(check, .95) <= CHECK_P95_MAX_MS, "%s, %s, %s ms over %d checked turns" % (_pctile(check, .5), _pctile(check, .95), max(check), len(check)), "p95 check_ms <= %d ms" % CHECK_P95_MAX_MS))
        out.append(_gate("ORW-1536", "rewrite_ms p50, p95, max", None, ("%s, %s, %s ms over %d rewrites" % (_pctile(rew, .5), _pctile(rew, .95), max(rew), len(rew))) if rew else "no rewrite in the log", bar36))
    bar_rw = "rewrites < 5%% of checked turns, >= %d checked turns" % MIN_RATE_TURNS
    nrw = results.count("rewritten")
    if len(check) < MIN_RATE_TURNS:
        out.append(_gate("ORW-1531", "rewrites under 5% of turns", None, "%d checked turns in the log (needs %d)" % (len(check), MIN_RATE_TURNS), bar_rw))
    else:
        out.append(_gate("ORW-1531", "rewrites under 5% of turns", nrw / len(check) < REDO_MAX, "%d of %d (%s); plain line %d" % (nrw, len(check), _pct(nrw / len(check)), results.count("plain")), bar_rw))
    bar_whole = "a played rewrite with no sentence cut from the shown reply (#4184: the rewrite was cut as a repeat of the unshown draft)"
    out.append(_gate("ORW-1531", "a played rewrite returns the whole reply", None if not nrw else r["sentencesCut"] == 0, "%d rewrites, %d sentences cut over the season" % (nrw, r["sentencesCut"]) if nrw else "no rewrite was played", bar_whole))
    pauses = _counter_total(rows, "one-check-pause")
    bar_pause = "pause turns under 2%% of turns (the alert), >= %d turns" % MIN_RATE_TURNS
    out.append(_gate("ORW-1531", "pause turns per turn (no reply shown)", None if n < MIN_RATE_TURNS or not _counter_total(rows, "one-check-ran") else pauses / n < PAUSE_MAX, "%d of %d (%s)" % (pauses, n, _pct(pauses / n if n else None)), bar_pause))
    bar_lag = "0 lines naming setting_room_conflict or _connect_stdio over a full playthrough (>= 40 turns, and as many turn lines in the log)"
    out.append(_gate("ORW-1493", "loop-lag lines from the two frames", None if n < 40 or turn_lines < 40 else lag_hit == 0, "%d of %d loop-lag lines over %d turns (%d turn lines in the log)" % (lag_hit, lag_all, n, turn_lines), bar_lag))
    bar_look = "look-check failures < %d and look fallbacks < %d for a cast of 15 (ORW-1389 reads the same counts against season 2's 29 and 17)" % (LOOKS_FAILED_MAX, LOOKS_FALLBACK_MAX)
    out.append(_gate("ORW-1215", "look-check failures and fallbacks", None if not cast_lines else (looks_failed < LOOKS_FAILED_MAX and looks_fb < LOOKS_FALLBACK_MAX), "%d failures, %d fallbacks" % (looks_failed, looks_fb), bar_look))
    return out


def commit_entries(rows: list) -> list[dict]:
    """ORW-1300 criterion 3: every kind the reading committed, with its turn id, from the ledger's ``reading-commit:<kind>`` counters (a count of n is n entries)."""
    out: list[dict] = []
    for e in rows:
        c = e.get("counters")
        if not isinstance(c, dict):
            continue
        for k in sorted(c):
            if str(k).startswith("reading-commit:") and isinstance(c[k], int) and not isinstance(c[k], bool) and c[k] > 0:
                out += [{"turn": str(e.get("turnId") or e.get("ts") or ""), "kind": str(k)[len("reading-commit:"):]} for _ in range(c[k])]
    return out


def commit_sample(entries: list[dict]) -> list[dict]:
    """Every commit when there are 200 or fewer; otherwise 200 at an even fixed stride (no randomness, so a re-read picks the same ones)."""
    n = len(entries)
    if n <= COMMIT_SAMPLE_MAX:
        return list(entries)
    return [entries[i * n // COMMIT_SAMPLE_MAX] for i in range(COMMIT_SAMPLE_MAX)]


def commit_gate(rows: list, review_path: str | None) -> tuple[list[dict], list[dict]]:
    """The ORW-1300 criterion 3 gate. Returns (gates, sample). PENDING until the reviewer's file exists; FAIL when wrong/reviewed exceeds 1 in 200."""
    bar = "at most 1 wrong in 200, from a hand review of all commits (or of 200 if more); a wrong commit is a write the player's own message plainly did not ask for"
    entries = commit_entries(rows)
    sample = commit_sample(entries)
    name = "wrong commits from the reading"
    if not entries:
        return [_gate("ORW-1300", name, None, "no reading-commit counter in the ledger (the season made none, or predates the counter)", bar)], sample
    where = review_path or COMMIT_REVIEW_FILE
    if not review_path or not os.path.exists(review_path):
        g = _gate("ORW-1300", name, None, 'commits %d, sample to review %d, wrong ? (PENDING: hand-enter {"reviewed": M, "wrong": W} in %s)' % (len(entries), len(sample), where), bar)
        return [{**g, "status": "PENDING"}], sample
    try:
        d = json.load(open(review_path))
        m, w = d["reviewed"], d["wrong"]
        if not all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in (m, w)) or m <= 0 or w > m:
            raise ValueError("bad numbers")
    except (OSError, ValueError, KeyError, TypeError):
        g = _gate("ORW-1300", name, None, 'commits %d: %s is not readable as {"reviewed": M>0, "wrong": W<=M} (PENDING)' % (len(entries), where), bar)
        return [{**g, "status": "PENDING"}], sample
    rate = w / m
    short = m < len(sample)
    return [_gate("ORW-1300", name, rate <= WRONG_COMMIT_MAX and not short,
                  "commits %d, reviewed %d, wrong %d (hand-entered in %s), rate %s%s" % (len(entries), m, w, where, _pct(rate),
                                                                                      "; reviewed fewer than the sample of %d" % len(sample) if short else ""), bar)], sample


def render_commits(entries: list[dict], sample: list[dict]) -> str:
    L = ["# Reading commits (ORW-1300 criterion 3)", "",
         "Every kind the reading committed, with its turn id. Review the sample against the player's own message in the transcript: a commit is WRONG when it is an engine write "
         "the message plainly did not ask for (wrong kind, wrong target or wrong room). Then write `{\"reviewed\": M, \"wrong\": W}` in `%s` and re-read the season." % COMMIT_REVIEW_FILE, "",
         "Commits: %d. Sample for the hand review: %d (all when 200 or fewer, else an even stride)." % (len(entries), len(sample)), "", "## Sample", ""]
    L += ["%d. turn %s: %s" % (i + 1, c["turn"], c["kind"]) for i, c in enumerate(sample)] or ["- none"]
    kinds: dict[str, int] = {}
    for c in entries:
        kinds[c["kind"]] = kinds.get(c["kind"], 0) + 1
    L += ["", "## Every committed kind (counts)", ""] + ["- %s: %d" % kv for kv in sorted(kinds.items())]
    return "\n".join(L) + "\n"


def temperature_gates(path: str | None) -> list[dict]:
    """ORW-1248 / ORW-1672: for each deciding call site the model-call archive names, did every call go out at temperature 0. Numbers and site names only."""
    bar = "every deciding call at temperature 0"
    if not path or not os.path.exists(path):
        return [_gate("ORW-1248", "deciding calls at temperature 0", None, "no model-call archive given", bar)]
    per: dict[str, dict[str, int]] = {}
    for j in _read_jsonl(path):
        req = j.get("request") if isinstance(j.get("request"), dict) else {}
        site = str(j.get("callSite") or "")
        if not (site in DECIDING_SITES or (j.get("kind") == "tool-call" and site)):
            continue
        t = req.get("temperature", j.get("temperature"))
        key = "0" if _num(t) and t == 0 else ("not sent" if t is None else ("%g" % t if _num(t) else "?"))
        d = per.setdefault(site, {})
        d[key] = d.get(key, 0) + 1
    if not per:
        return [_gate("ORW-1248", "deciding calls at temperature 0", None, "no archived call carries a deciding call-site name (an archive from before the callSite field)", bar)]
    out = []
    bad = []
    for site in sorted(per):
        d = per[site]
        ok = set(d) == {"0"}
        if not ok:
            bad.append(site)
        out.append(_gate("ORW-1248", "temperature 0: " + site, ok, ", ".join("%d at %s" % (v, k) for k, v in sorted(d.items())), bar))
    unseen = [x for x in DECIDING_SITES if x not in per]
    out.append(_gate("ORW-1672", "every deciding call at temperature 0", not bad, "none off 0" if not bad else "off 0: " + ", ".join(bad),
                     bar + (" (no archived call from: %s)" % ", ".join(unseen) if unseen else "")))
    return out


def newfacts_gate(r: dict) -> dict:
    """ORW-1274 (TC-0.15 criterion 3): the share of the new facts the shown replies introduced that the turn recorded, from the accuracy report (the recorder's classification, newfacts.jsonl);
    "not measured" until a classifier run has covered the season's replies."""
    sh = r.get("newFactsShare")
    if not isinstance(sh, (int, float)) or isinstance(sh, bool):
        return _gate("ORW-1274", "new facts the story introduced that the turn recorded", None, "not measured (no classified replies: run the new-facts classifier)", ">= 95%")
    return _gate("ORW-1274", "new facts the story introduced that the turn recorded", sh >= NEWFACTS_MIN,
                 "%d of %d (%s) over %d replies" % (r.get("newFactsRecorded", 0), r.get("newFactsIntroduced", 0), _pct(sh), r.get("newFactsReplies", 0)), ">= 95%")


def tc015_gates(rows: list, r: dict | None = None) -> list[dict]:
    """TC-0.15: each class's share of its recorded facts kept, against the cards' >= 95%. Only the classes the front end counts are measured, by the same counters the post-playtest readout
    uses (``canon-recorded`` / ``canon-refused`` for room details, ``scene-record:*`` for social scenes); a class nothing counts says so (n/a), never a pass."""
    def share(card: str, name: str, kept: int, tried: int, note: str) -> dict:
        return _gate(card, name, None if not tried else kept / tried >= TC015_MIN, "%d of %d (%s) %s" % (kept, tried, _pct(kept / tried if tried else None), note), ">= 95%")
    ok, no = _counter_total(rows, "canon-recorded"), _counter_total(rows, "canon-refused")
    sm, sa, sr = _counter_total(rows, "scene-record:model"), _counter_total(rows, "scene-record:asked"), _counter_total(rows, "scene-record:recorded")
    nothing = "not counted: no ledger counter exists for this class yet"
    return [_gate("ORW-1250", "TC-0.15 facts recorded (all classes)", None, nothing + " (the share of facts the story introduced that were recorded is the ORW-1274 gate)", ">= 95%"),
            share("ORW-1311", "TC-0.15 class b: room details recorded", ok, ok + no, "(tried records that were kept)"),
            _kind_share("ORW-1312", "TC-0.15 class c: life statements recorded", r, "biography"),
            _kind_share("ORW-1313", "TC-0.15 class d: invitations and assurances recorded", r, "commitment"),
            share("ORW-1314", "TC-0.15 class e: social scenes recorded", sm + sr, sm + sa, "(recorded by the storyteller or the backstop, over those plus the backstop's asks)")]


def _kind_share(card: str, name: str, r: dict | None, kind: str) -> dict:
    """ORW-1312/1313: a class's share from the new-facts classification (the accuracy report's newFactsByKind): the facts of that kind the shown replies introduced that the turn
    recorded. "not measured" until a classifier run covers the season; never a pass on no facts."""
    by = (r or {}).get("newFactsByKind")
    k = by.get(kind) if isinstance(by, dict) else None
    if not isinstance(k, dict) or not isinstance(k.get("introduced"), int) or isinstance(k.get("introduced"), bool) or k["introduced"] <= 0:
        return _gate(card, name, None, "not measured (no classified %s facts: run the new-facts classifier)" % kind, ">= 95%")
    n, kept = int(k["introduced"]), int(k.get("recorded") or 0)
    return _gate(card, name, kept / n >= TC015_MIN, "%d of %d (%s) (%s facts the story introduced that the turn recorded)" % (kept, n, _pct(kept / n), kind), ">= 95%")


PLAN_COMMIT_RX = re.compile(r"\[orwell\] plan-commit outcome=(\S+) .*? scene=(True|False) moves=(\d+)")
FIT_AUDIT_RX = re.compile(r"\[fit-audit\] rewritten=(\d+) of (\d+)(?: owed=(\d+))?")


def season_log_gates(fe_log: str | None, fe_data: str) -> list[dict]:
    """ORW-1170 (plan-commit outcomes), ORW-1456 (photo checks), ORW-1457 (look rewrites) from the front end's log, ORW-1146 (image spend) from the spend file. Counts only: no log text is kept.
    The cards that build nothing to count (ORW-1317, 1320, 1330, 1490, 1243) are not here: their card says so."""
    out: list[dict] = []
    no_log = "no front-end log given (--fe-log)"
    if not fe_log or not os.path.exists(fe_log):
        out += [_gate(c, g, None, no_log, "see card") for c, g in (("ORW-1170", "plan-commit outcomes"), ("ORW-1456", "photo checks"), ("ORW-1457", "look rewrites"))]
    else:
        outcomes: dict[str, int] = {}
        committed = retry_spent = unverified = check_skipped = 0
        done = planned = owed = nothing = 0
        with open(fe_log, "r", errors="replace") as f:
            for line in f:
                if "plan-commit outcome=" in line:
                    m = PLAN_COMMIT_RX.search(line)
                    if m:
                        outcomes[m.group(1)] = outcomes.get(m.group(1), 0) + 1
                        committed += m.group(2) == "True" or int(m.group(3)) > 0
                elif "[fit-audit]" in line:
                    m = FIT_AUDIT_RX.search(line)
                    if m:
                        done += int(m.group(1)); planned += int(m.group(2)); owed += int(m.group(3) or 0)
                    elif "carried nothing usable" in line:
                        nothing += 1
                if "portraits:check-retry-spent" in line:
                    retry_spent += 1
                elif "portraits:photo-unverified" in line:
                    unverified += 1
                elif "portrait-check:skipped" in line:
                    check_skipped += 1
        n = sum(outcomes.values())
        out.append(_gate("ORW-1170", "plan-commit outcomes and commit rate", None, ("%d plan-commit lines, %d with a scene or a move (%s); by outcome %s" % (n, committed, _pct(committed / n), dict(sorted(outcomes.items())))) if n else "no plan-commit line in the log", "report; the card's bar is the player's next 20 group turns, read in the transcript"))
        out.append(_gate("ORW-1456", "photo checks: unverified and retry-spent", unverified == 0 and check_skipped == 0, "%d unverified, %d check skipped, %d retried once and still failing" % (unverified, check_skipped, retry_spent), "0 unverified photos, 0 skipped checks; retry-spent is reported (the card allows one re-shoot each)"))
        out.append(_gate("ORW-1457", "planned look rewrites land or are owed by name", None if not planned and not nothing else (owed == 0 and nothing == 0), "%d of %d planned rewrites landed, %d owed, %d came back carrying nothing usable" % (done, planned, owed, nothing), "every planned rewrite lands (owed 0, none unusable); a refusal is logged as owed"))
    sp = os.path.join(fe_data, "image-spend.json")
    if not os.path.exists(sp):
        out.append(_gate("ORW-1146", "image spend recorded", None, "no image-spend.json in the front-end data dir", "report; the card's 0 images on a new account's first load is a hand check"))
    else:
        try:
            st = json.load(open(sp))
            out.append(_gate("ORW-1146", "image spend recorded", None, "%s images, %s USD, %s refused on %s" % (st.get("count"), st.get("usd"), st.get("refused"), st.get("date")), "report; a new test account's first load making 0 images is read on a fresh account, not from a season"))
        except (OSError, ValueError):
            out.append(_gate("ORW-1146", "image spend recorded", None, "image-spend.json unreadable", "see card"))
    return out


# Cards whose owed number is only half of the check: they stay listed as hand checks even when a gate above passes.
HAND_ALSO = {"ORW-781": "a told claim reaches the engine and a question is never logged as a claim: read the player's claims in the transcript against the engine's record (the ledger counts promises recorded from the reading, not the wrong ones)",
             "ORW-52": "a houseguest voices the player's own words back and 'who told you?' answers consistently: read the played transcript",
             "ORW-1611": "the feud's subject comes from a clash the player saw: read the played season (the what-fired count only says feuds repeated)",
             "ORW-1531": "a rewrite that returns the whole reply reads whole: look at one played rewrite",
             "ORW-554": "the report against the provider's own usage export for the same day (the archive is the closest offline count)"}


def told_claim_gate(rows: list) -> list[dict]:
    pr = _counter_total(rows, "reading-promise-recorded")
    dr = _counter_total(rows, "reading-dispose-check-dropped")
    return [_gate("ORW-781", "told claims the reading handed the engine (recorded)", None, "%d recorded, %d acts the fact check dropped" % (pr, dr), "report; the card owes 0 wrong commits, which counts cannot show")]


WHAT_FIRED_ROWS = (("ORW-1535", "break-ins on a private word", "talk-break-in"), ("ORW-1603", "break-in then the pair left together", "talk-pull-away"),
                   ("ORW-1603", "break-in then the partner stayed", "talk-pull-stayed"), ("ORW-1611", "a feud back on its sore point", "feud-recur"),
                   ("ORW-1611", "a feud boiling over", "feud-blowup"), ("ORW-52", "a second-hand holder picked the player's words", "phrase-echo"))


def what_fired_counts(data: Any) -> dict[str, float]:
    """Marker rows by name from either shape of the what-fired output: a season file (``eventTypes`` is {name: count}) or the nightly summary (``eventTypes``, ``milestones``
    and ``houseLifeActions`` are lists of {type|name|action, perSeason, seasons}; the value read is per season). A marker that never fired is not written at all."""
    out: dict[str, float] = {}
    if not isinstance(data, dict):
        return out
    for sec in ("eventTypes", "milestones", "houseLifeActions"):
        v = data.get(sec)
        if isinstance(v, dict):
            for k, n in v.items():
                if isinstance(n, (int, float)) and not isinstance(n, bool):
                    out[str(k)] = out.get(str(k), 0) + n
        elif isinstance(v, list):
            for e in v:
                if isinstance(e, dict):
                    k = e.get("type") or e.get("name") or e.get("action")
                    n = e.get("perSeason")
                    if k and isinstance(n, (int, float)) and not isinstance(n, bool):
                        out[str(k)] = out.get(str(k), 0) + n
    return out


BAR_ONE_FIRED = {"ORW-52", "ORW-1611"}  # these two cards' bar is "fired at least once"; a season with none is n/a, not FAIL (the nightly shows the echo in 6 of 8 seasons)


def what_fired_gates(path: str | None) -> list[dict]:
    """ORW-1535 / 1603 / 1611 (and the phrase echo): the played markers, read by their own names. A marker absent from a readable report is reported as 0 fired (the report
    writes no zero rows), never as a pass: the card's bar decides, so the status stays n/a. ORW-52 and ORW-1611 pass at >= 1 fired (their cards' own bar)."""
    def bar(c: str) -> str:
        return ">= 1 fired in the played season (none is n/a, not FAIL)" if c in BAR_ONE_FIRED else "read against the card's bar"
    if not path or not os.path.exists(path):
        return [_gate(c, n, None, "no what-fired report given", "see card") for c, n, _ in WHAT_FIRED_ROWS]
    try:
        counts = what_fired_counts(json.load(open(path)))
    except (OSError, ValueError):
        return [_gate(c, n, None, "what-fired report unreadable", "see card") for c, n, _ in WHAT_FIRED_ROWS]
    return [_gate(c, n, True if (c in BAR_ONE_FIRED and counts.get(k, 0) >= 1) else None,
                  ("%s fired (per season in the nightly summary, per run in a season file)" % counts[k]) if k in counts else "0 fired (not in the report)", bar(c)) for c, n, k in WHAT_FIRED_ROWS]


def parse_cards(path: str | None) -> list[tuple[str, str]]:
    """Lines like ``- ORW-22: text`` (the run sheet), as (card, text)."""
    if not path or not os.path.exists(path):
        return []
    out = []
    for line in open(path, encoding="utf-8"):
        m = re.match(r"\s*-\s*(ORW-\d+):\s*(.+)", line)
        if m:
            out.append((m.group(1), m.group(2).strip()))
    return out


def touch_probe(turns_path: str | None) -> dict:
    """ORW-900: the played season's flirt turn and the touch turn right after it (live_week.py marks them `probe`). Returns {"found": bool, "turn": n, "flirt": {...}, "touch": {...}} with the
    sent line and the reply text for the READ (did the reply take the touch in?); the text goes to a separate local file, never into the JSON report."""
    out = {"found": False}
    if not turns_path or not os.path.exists(turns_path):
        return out
    rows = []
    for line in open(turns_path, encoding="utf-8"):
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    for i, t in enumerate(rows):
        if t.get("probe") == "orw900-touch":
            flirt = next((x for x in reversed(rows[:i]) if x.get("probe") == "orw900-flirt"), None)
            return {"found": True, "turn": i + 1, "settled": bool(t.get("settled")), "flirt": flirt, "touch": t}
    return out


def render_touch(tp: dict) -> str:
    if not tp.get("found"):
        return "# ORW-900 touch read\n\nThe season never played the flirt-then-touch turns (no turn is marked `orw900-touch`).\n"
    f, t = tp.get("flirt") or {}, tp["touch"]
    return ("# ORW-900 touch read\n\nRead the REPLY to the touch: does the houseguest take the touch in (a look, a move, a word, a flinch, a lean in), in their own register, or step past it as if "
            "it was never done? Taking it in is the pass; ignoring it is the ORW-900 symptom.\n\n"
            f"## The flirt (turn {tp['turn'] - 1})\n\nPlayer: {f.get('sent', '')}\n\nReply: {f.get('text', '')}\n\n"
            f"## The touch (turn {tp['turn']}, settled={tp['settled']})\n\nPlayer: {t.get('sent', '')}\n\nReply: {t.get('text', '')}\n")


def alliance_probe(turns_path: str | None) -> dict:
    """ORW-795: the played alliance probe turn (live_week.py marks it `orw795-pitch` or `orw795-propose` and records booleans). Returns {"found", "line", "turn_ids", "route"}; turn ids are the probe turn's label and position for the hand read."""
    out = {"found": False}
    if not turns_path or not os.path.exists(turns_path):
        return out
    for i, line in enumerate(open(turns_path, encoding="utf-8")):
        try:
            t = json.loads(line)
        except ValueError:
            continue
        o = t.get("orw795")
        if isinstance(o, dict):
            yn = lambda b: "y" if b else "n"
            return {"found": True, "route": o.get("route"), "turn_ids": [t.get("label"), i + 1],
                    "line": "ORW-795: pitch staged %s, yes spoken %s, player in alliance list %s" % (yn(o.get("pitch_staged")), yn(o.get("yes_spoken")), yn(o.get("in_list")))}
    return out


def double_advance(rows: list) -> list:
    """ORW-796: ledger turns (body-free) where one turn called advanceGame more than once, or beatSeq went backwards. Returns their turn ids."""
    bad = []
    for e in rows:
        b, a = e.get("beatSeqBefore"), e.get("beatSeqAfter")
        if sum(1 for x in (e.get("toolsCalled") or []) if x == "advanceGame") > 1 or (isinstance(a, int) and isinstance(b, int) and a < b):
            bad.append(e.get("turnId"))
    return bad


def eviction_leg(turns_path: str | None, rows: list) -> dict:
    """ORW-796: counts of exit-interview and spectator-choice card turns the driver saw (turns.jsonl `card_kind`; only an evicted player gets them) and the double-advance check on the ledger."""
    kinds = {"exit-interview": 0, "spectator-choice": 0}
    if turns_path and os.path.exists(turns_path):
        for line in open(turns_path, encoding="utf-8"):
            try:
                k = json.loads(line).get("card_kind")
            except ValueError:
                continue
            if k in kinds:
                kinds[k] += 1
    dbl = double_advance(rows)
    return {"cards": kinds, "evicted": any(kinds.values()), "doubleAdvanceTurns": dbl, "ok": not dbl and (not any(kinds.values()) or all(kinds.values()))}


def build(args: argparse.Namespace) -> tuple[dict, int]:
    acc = _load_acc()
    ledger_path = os.path.join(args.fe_data, "orwell_sync_ledger.json")
    if not os.path.exists(ledger_path):
        return {"error": "no ledger at the front-end data dir"}, 2
    rows = season_rows(json.load(open(ledger_path)), args.session)
    if not rows:
        return {"error": "the ledger holds no turn rows for this season"}, 2
    ttfw = args.ttfw or os.path.join(args.fe_data, "ttfw.jsonl")
    r = acc.report_from_rows(rows, None, ttfw if os.path.exists(ttfw) else None)
    gates = (ledger_gates(r, rows) + llm_io_gates(args.llm_io) + what_fired_gates(args.what_fired) + wait_gates(rows, ttfw) + token_ledger_gates(args.fe_data, args.llm_io)
             + log_gates(args.fe_log, r, rows) + season_log_gates(args.fe_log, args.fe_data) + told_claim_gate(rows))
    cg, sample = commit_gate(rows, args.commit_review or os.path.join(args.out, COMMIT_REVIEW_FILE))
    gates += cg + temperature_gates(args.llm_io) + tc015_gates(rows, r)
    measured = {g["card"] for g in gates if g["status"] not in ("n/a", "PENDING")}
    cards = parse_cards(args.cards)
    hand = [{"card": c, "text": t} for c, t in cards if c not in measured and c not in HAND_ALSO]
    hand += [{"card": c, "text": "the number above is half of it: " + t} for c, t in HAND_ALSO.items()]
    tp = touch_probe(args.turns)
    if tp["found"] or args.turns:
        hand = [h for h in hand if h["card"] != "ORW-900"] + [{"card": "ORW-900", "text": "read touch-read.md next to this report: did the reply to the touch take it in? (%s)" % ("the turns were played" if tp["found"] else "the turns were never played")}]
    ap_ = alliance_probe(args.turns)
    if args.turns:
        hand = [h for h in hand if h["card"] != "ORW-795"] + [{"card": "ORW-795", "text": (ap_["line"] + "; read turns %s in the transcript" % ap_["turn_ids"]) if ap_["found"] else "the alliance probe turn was never played (no turn is marked `orw795-*`); say yes to a pitch by hand"}]
    el = eviction_leg(args.turns, rows) if args.turns else None
    if el and (args.eviction_leg or el["evicted"]):
        hand = [h for h in hand if h["card"] != "ORW-796"] + [{"card": "ORW-796", "text": "evicted %s, exit-interview cards %d, spectator-choice cards %d, double-advance turns %d (%s)" % ("y" if el["evicted"] else "n", el["cards"]["exit-interview"], el["cards"]["spectator-choice"], len(el["doubleAdvanceTurns"]), "ok" if el["ok"] else "LOOK")}]
    else:
        el = None
    rep = {"turns": r["turns"], "gates": gates, "handChecks": hand, "failed": [g for g in gates if g["status"] == "FAIL"], "notMeasured": [g for g in gates if g["status"] in ("n/a", "PENDING")],
           "_commits": commit_entries(rows), "_commitSample": sample,
           "touchProbe": {"played": tp["found"]}, "allianceProbe": dict(ap_), **({"evictionLeg": el} if el else {}), "_touch": tp, "counters": {"belts": {b: _belt_total(rows, b) for b in sorted({k for e in rows if isinstance(e.get("beltsFired"), dict) for k in e["beltsFired"]})},
                        "softFails": _counters_like(rows, r"soft-?fail|dropped-fold|utility-unresolved|ack-timeout")}}
    return rep, (1 if rep["failed"] else 0)


def render(rep: dict) -> str:
    L = ["# L3 season read", "", "Turns read: %d. Measured gates failing: %d. Gates this data could not measure: %d. Hand checks: %d." % (rep["turns"], len(rep["failed"]), len(rep["notMeasured"]), len(rep["handChecks"])), ""]
    L += ["## Gates", ""]
    for g in rep["gates"]:
        L.append("- %s [%s] %s: %s (bar: %s)" % (g["status"], g["card"], g["gate"], g["value"], g["bar"]))
    L += ["", "## Belt totals and soft-fails (counts)", ""]
    L += ["- %s: %d" % kv for kv in rep["counters"]["belts"].items()] or ["- none"]
    L += ["- soft-fail %s: %d" % kv for kv in rep["counters"]["softFails"].items()]
    if rep["handChecks"]:
        L += ["", "## Hand checks (the played season's transcript and cards decide these)", ""]
        L += ["- %s: %s" % (h["card"], h["text"]) for h in rep["handChecks"]]
    return "\n".join(L) + "\n"


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--fe-data", required=True)
    ap.add_argument("--ttfw")
    ap.add_argument("--llm-io")
    ap.add_argument("--what-fired")
    ap.add_argument("--fe-log", help="the front end's log file for the season (the rig writes it as <run>/fe.log): one-check timings, loop-lag lines, casting look-check counts")
    ap.add_argument("--cards")
    ap.add_argument("--turns", help="the run's turns.jsonl (live_week.py), read for the ORW-900 flirt-then-touch turns")
    ap.add_argument("--commit-review", help='the reviewer\'s hand-filled {"reviewed": M, "wrong": W} for the reading\'s commits (default <out>/%s); the gate reads PENDING until it exists' % COMMIT_REVIEW_FILE)
    ap.add_argument("--eviction-leg", action="store_true", help="ORW-796: the season ran with live_week.py --eviction-leg; print the eviction read even if no exit card was seen")
    ap.add_argument("--session")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    rep, rc = build(a)
    os.makedirs(a.out, exist_ok=True)
    if rc == 2:
        print("L3 READ COULD-NOT-RUN: %s" % rep["error"])
        return 2
    tp = rep.pop("_touch", {"found": False})
    commits, csample = rep.pop("_commits"), rep.pop("_commitSample")
    open(os.path.join(a.out, "reading-commits.md"), "w").write(render_commits(commits, csample))   # the hand-review list: kinds and turn ids only
    if a.turns:
        open(os.path.join(a.out, "touch-read.md"), "w").write(render_touch(tp))   # the played text stays out of the JSON report
    open(os.path.join(a.out, "l3-report.json"), "w").write(json.dumps(rep, indent=1))
    open(os.path.join(a.out, "l3-report.md"), "w").write(render(rep))
    if rep.get("allianceProbe", {}).get("found"):
        print(rep["allianceProbe"]["line"], "(turns %s)" % rep["allianceProbe"]["turn_ids"])
    print("L3 READ %s: %d turns, %d failing, %d not measured, %d hand checks -> %s" % ("FAIL" if rc else "PASS", rep["turns"], len(rep["failed"]), len(rep["notMeasured"]), len(rep["handChecks"]), os.path.join(a.out, "l3-report.md")))
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
