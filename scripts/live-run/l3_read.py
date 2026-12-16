#!/usr/bin/env python3
"""ORW-1299 and the played-season gates: ONE read of a played season, ONE report.

Reads, never writes game state: the front end's sync ledger (the season's turn rows), the first-word timing file, the model-call archive (token curve and cache hit), and
optionally the nightly what-fired report (a JSON file) and a card list. Standard library plus the accuracy report module (imported by path, as the doctor does).
Counts and rates only: no text, no names, no orientation values. A card with no number here says "hand check" and keeps its own text.

    python3 scripts/live-run/l3_read.py --fe-data DIR [--ttfw FILE] [--llm-io FILE] [--what-fired FILE] [--cards FILE] [--session ID] --out DIR

Exit 0 when every measured gate passes (hand checks are listed, never failed), 1 when any measured gate fails, 2 when there is nothing to read.
Writes ``l3-report.md`` and ``l3-report.json`` into ``--out``.
"""
from __future__ import annotations

import argparse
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
VOICED_MIN = 0.95             # ORW-1273 / ORW-1286
TTFW_P50_MAX_MS = 7000        # ORW-1246/1249/1251: first word about 7 s
BRIDGE_P50_MAX_MS = 8000      # ORW-910: the 8 s bar on the player's wait
CACHE_HIT_MIN = 0.90          # ORW-555
TOKEN_CURVE_MAX_GROWTH = 1.25  # ORW-1491: the last tenth of calls against the first, after the 60-row trim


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
    g.append(_gate("ORW-1288", "auto-move-npc belt", am == 0, str(am), "0"))
    # accuracy readouts (1246/1247/1249/1250/1251/1270/1271/1272/1273/1275/1279)
    g.append(_gate("ORW-1270", "shown replies that contradicted a closed fact", r["contradictionsShown"] == 0 if isinstance(r["contradictionsShown"], int) else None, str(r["contradictionsShown"]), "0"))
    g.append(_gate("ORW-1272", "out-of-sync turns", r["desyncTurns"] == 0, str(r["desyncTurns"]), "0"))
    g.append(_gate("ORW-1279", "out-of-sync turns from who-is-in-the-room", r["desyncTurns"] == 0, str(r["desyncTurns"]), "0 (the ledger does not split by cause)"))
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


def what_fired_gates(path: str | None) -> list[dict]:
    """ORW-1535 / 1603 / 1611 (and the phrase echo): the played markers, read by their own names. A marker absent from a readable report is reported as 0 fired (the report
    writes no zero rows), never as a pass: the card's bar decides, so the status stays n/a."""
    if not path or not os.path.exists(path):
        return [_gate(c, n, None, "no what-fired report given", "see card") for c, n, _ in WHAT_FIRED_ROWS]
    try:
        counts = what_fired_counts(json.load(open(path)))
    except (OSError, ValueError):
        return [_gate(c, n, None, "what-fired report unreadable", "see card") for c, n, _ in WHAT_FIRED_ROWS]
    return [_gate(c, n, None, ("%s fired (per season in the nightly summary, per run in a season file)" % counts[k]) if k in counts else "0 fired (not in the report)", "read against the card's bar") for c, n, k in WHAT_FIRED_ROWS]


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
    gates = ledger_gates(r, rows) + llm_io_gates(args.llm_io) + what_fired_gates(args.what_fired)
    measured = {g["card"] for g in gates if g["status"] != "n/a"}
    cards = parse_cards(args.cards)
    hand = [{"card": c, "text": t} for c, t in cards if c not in measured]
    tp = touch_probe(args.turns)
    if tp["found"] or args.turns:
        hand = [h for h in hand if h["card"] != "ORW-900"] + [{"card": "ORW-900", "text": "read touch-read.md next to this report: did the reply to the touch take it in? (%s)" % ("the turns were played" if tp["found"] else "the turns were never played")}]
    rep = {"turns": r["turns"], "gates": gates, "handChecks": hand, "failed": [g for g in gates if g["status"] == "FAIL"], "notMeasured": [g for g in gates if g["status"] == "n/a"],
           "touchProbe": {"played": tp["found"]}, "_touch": tp, "counters": {"belts": {b: _belt_total(rows, b) for b in sorted({k for e in rows if isinstance(e.get("beltsFired"), dict) for k in e["beltsFired"]})},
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
    ap.add_argument("--cards")
    ap.add_argument("--turns", help="the run's turns.jsonl (live_week.py), read for the ORW-900 flirt-then-touch turns")
    ap.add_argument("--session")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    rep, rc = build(a)
    os.makedirs(a.out, exist_ok=True)
    if rc == 2:
        print("L3 READ COULD-NOT-RUN: %s" % rep["error"])
        return 2
    tp = rep.pop("_touch", {"found": False})
    if a.turns:
        open(os.path.join(a.out, "touch-read.md"), "w").write(render_touch(tp))   # the played text stays out of the JSON report
    open(os.path.join(a.out, "l3-report.json"), "w").write(json.dumps(rep, indent=1))
    open(os.path.join(a.out, "l3-report.md"), "w").write(render(rep))
    print("L3 READ %s: %d turns, %d failing, %d not measured, %d hand checks -> %s" % ("FAIL" if rc else "PASS", rep["turns"], len(rep["failed"]), len(rep["notMeasured"]), len(rep["handChecks"]), os.path.join(a.out, "l3-report.md")))
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
