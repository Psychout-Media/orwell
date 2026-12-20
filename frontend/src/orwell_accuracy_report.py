"""ORW-1252: the season accuracy report, the ONE implementation of every accuracy number.

Standard library only. It imports nothing from the app (no ``src``, no ``core``), opens no database, and only READS the ledger file (and the timing file),
so the doctor can run it by file path with an isolated interpreter (``python3 -I orwell_accuracy_report.py <ledger.json> [<ttfw.jsonl>]``) as any user, on a stopped
service, and leave nothing behind. The app's ``orwell_sync_ledger.accuracy_report`` calls ``report_from_rows`` here.
"""
from __future__ import annotations

import json
import re
import os
import sys
from typing import Any, Optional

#: ORW-1252: belt names the report reads. Reply written again (the model was asked for a second try); the plain engine line shown instead of the reply; an engine event
#: (an exit or a ceremony step in the player's room) the reply did not voice, found and re-grounded after the fact.
REDO_BELTS = ("reply-redo",)
FALLBACK_LINE_BELT_PREFIXES = ("fallback-line:", "forced-tool-fallback-line")
UNVOICED_BELT_MARKER = "unvoiced"


#: ORW-1252 review fix: every place that removes sentences from a shown reply, by function, and whether it feeds ``sentencesCut`` yet. ``sentencesCut`` is a floor
#: until the second list is empty; the report says "counted at N of M known removal sites". A site moves to the first list when it calls ``note_guard_sample``.
REMOVAL_SITES_COUNTED = (
    "screen_presence_wall", "_confession_guard", "_knowledge_wall_guard",
    "_player_voice_guard", "_screen_role_claims_core", "_emit_guarded_scene (comp-repeat)",
    "every other guard that calls guard_cuts.record_cut (refusal, fourth-wall, recital, leak-scrub, inline-planning, repeated-voice, orphan-continuation, replay-round, replay-prefix, predisplay-withhold, "
    "predisplay-drop, speaker-turn-seam, aside-screen, headcount-wall, engine-count-wall, wrong-tally-sentence, early-claim-sentence, scene-breaker and the outcome guards)",
)
REMOVAL_SITES_NOT_COUNTED: tuple = ()  # ORW-1271: every removal site now feeds `sentencesCut` (the six above at their own site, the rest through `guard_cuts.record_cut`)


#: ORW-1273 (TC-0.14): the share of engine events in the player's room that must be voiced the same turn; below it the report line says so.
VOICED_TARGET = 0.95
#: ORW-1269 (TC-0.10): the contract's targets for the measures that have a number today (decision record 0023, "How we will know it is accurate").
REDO_MAX_RATE = 0.05          # replies written twice: under 5% of turns
MIDTALK_TARGET = 1.0          # mid-talk departures voiced with a visible exit and a reason: 100%
#: ORW-1252, retargeted ORW-1306 (owner record on the card, 2026-12-19): time from message to first word, read as the season's p50. Under hold-until-checked the first word the
#: player sees IS the checked reply's one delivery (the loop stamps ``ttfw_ms`` on the first prose delta that leaves the hold), so the bound is the owners' accepted 10 to 15 s for a
#: held, checked reply (ruling 2026-12-01), not the pre-hold ~7 s streaming median.
TTFW_MAX_MS = 15000


#: ORW-1274 (TC-0.15): the share of new facts a shown reply introduced that the turn recorded; below it the report says so. ``newfacts.jsonl`` (next to the timing file) is written by the offline
#: classifier (``src/newfacts_run.py``), one line per classified reply: ``{"ts", "m": message id, "facts": [{"kind", "recorded": bool}], "reply": text, "records": [text, ...]}``.
NEWFACTS_TARGET = 0.95
NEWFACTS_SAMPLE_N = 20   # the replies a human checks the classification against, spread across the season
NEWFACTS_KINDS = ("room-detail", "biography", "commitment")   # what the three recorders write: room canon, the houseguest's own life, the open ledger (promise, plan, offer, invitation, claim)


#: ORW-1299 (TC-3.11): the removal gate, per extractor: the reading leaves under this share of read turns for it to commit.
SHADOW_MAX_RATE = 0.01


def strict_count(v: Any) -> int | None:
    """A count as stored: an int that is not a bool and not negative. Anything else is None (unreadable), never coerced."""
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


#: ORW-1330 (TC-7.6): the kept data blocks counted per turn by ``src/block_use.py`` (same ids, pinned by test_orw1330_block_use.py). ALREADY USED ("used") lists
#: what the narration should vary, so a "use" there is a repeat and its rates read the other way.
BLOCK_USE_IDS = ("canon", "threads", "open", "used", "learned")
BLOCK_USE_REPEAT = ("used",)


def season_block_use(rows) -> dict:
    """ORW-1330: per data block, the turns it was served, the turns whose shown reply used it, the items served and used, and both rates (counts only)."""
    acc: dict = {}
    for e in rows or []:
        cs = e.get("counters") if isinstance(e, dict) and isinstance(e.get("counters"), dict) else {}
        for bid in BLOCK_USE_IDS:
            sent = strict_count(cs.get("block-sent:" + bid))
            if not sent:
                continue
            used = min(strict_count(cs.get("block-used:" + bid)) or 0, sent)
            a = acc.setdefault(bid, {"turns": 0, "turnsUsed": 0, "items": 0, "itemsUsed": 0})
            a["turns"] += 1
            a["turnsUsed"] += 1 if used else 0
            a["items"] += sent
            a["itemsUsed"] += used
    return {bid: {**a, "turnRate": round(a["turnsUsed"] / a["turns"], 3), "itemRate": round(a["itemsUsed"] / a["items"], 3),
                  "reads": "repeat (lower is better)" if bid in BLOCK_USE_REPEAT else "use"} for bid, a in acc.items()}

def move_shares_by_day(rows: list) -> list[dict]:
    """ORW-1282 (TC-2.5): engine moves by reason category per finished game day, from the ``move-day:<day>:<category>`` counters. A finished day is noted on every later turn,
    so each count is read once (the largest), never summed. ``held`` is the wanders the share bound kept back."""
    days: dict[int, dict[str, int]] = {}
    for e in rows:
        for k, v in (e.get("counters") if isinstance(e.get("counters"), dict) else {}).items():
            parts = str(k).split(":")
            n = strict_count(v)
            if len(parts) != 3 or parts[0] != "move-day" or not parts[1].isdigit() or n is None:
                continue
            d = days.setdefault(int(parts[1]), {})
            d[parts[2]] = max(d.get(parts[2], 0), n)
    out = []
    for day, counts in sorted(days.items()):
        moves = {c: n for c, n in sorted(counts.items()) if c != "held"}
        total = sum(moves.values())
        if total:
            out.append({"day": day, "moves": total, "shares": {c: round(n / total, 3) for c, n in moves.items()}, "held": counts.get("held", 0)})
    return out


def _move_line(days: list) -> str:
    if not days:
        return "moves by reason: not measured"
    # the doctor's line keeps the latest three days; the JSON report holds every day
    return "moves by reason: " + "; ".join("day %d (%d) %s, held %d" % (d["day"], d["moves"], ", ".join("%s %s" % (c, _pct(v)) for c, v in d["shares"].items()), d["held"]) for d in days[-3:])


def newfacts_path(ttfw_path: str | None) -> str | None:
    return os.path.join(os.path.dirname(os.path.abspath(ttfw_path)), "newfacts.jsonl") if ttfw_path else None


def newfacts_summary(path: str | None, since_s: float, until_s: float, max_lines: int = 20000) -> dict:
    """ORW-1274: the new-facts share over the classified replies stamped inside [since_s, until_s] (epoch seconds): ``{introduced, recorded, replies, share, sample, byKind}`` (``byKind``: the same three numbers per kind).
    ``share`` is None until a reply is classified ("not measured"). ``sample`` is up to NEWFACTS_SAMPLE_N replies spread evenly across the window, with the shown text and the turn's
    records, for a human to check the classification against. A malformed line, or a fact of another kind, is skipped. Never raises."""
    out: dict = {"introduced": 0, "recorded": 0, "replies": 0, "share": None, "sample": [], "byKind": {k: {"introduced": 0, "recorded": 0, "share": None} for k in NEWFACTS_KINDS}}
    if not path:
        return out
    try:
        with open(path, "r", encoding="utf-8") as fh:
            lines = fh.readlines()[-max_lines:]
    except OSError:
        return out
    kept: list[dict] = []
    for ln in lines:
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        ts = e.get("ts") if isinstance(e, dict) else None
        if isinstance(ts, bool) or not isinstance(ts, (int, float)) or not since_s <= ts <= until_s or not isinstance(e.get("facts"), list):
            continue
        facts = [f for f in e["facts"] if isinstance(f, dict) and f.get("kind") in NEWFACTS_KINDS and isinstance(f.get("recorded"), bool)]
        out["replies"] += 1
        out["introduced"] += len(facts)
        out["recorded"] += sum(1 for f in facts if f["recorded"])
        for f in facts:  # ORW-1312/1313: each TC-0.15 class's own share (room-detail b, biography c, commitment d)
            k = out["byKind"][f["kind"]]
            k["introduced"] += 1
            k["recorded"] += 1 if f["recorded"] else 0
        kept.append({"ts": ts, "m": str(e.get("m") or "")[:80], "facts": facts, "reply": str(e.get("reply") or "")[:1200],
                     "records": [str(r)[:240] for r in (e.get("records") if isinstance(e.get("records"), list) else [])[:12]]})
    if out["introduced"]:
        out["share"] = round(out["recorded"] / out["introduced"], 3)
    for k in out["byKind"].values():
        if k["introduced"]:
            k["share"] = round(k["recorded"] / k["introduced"], 3)
    if kept:
        step = max(1, len(kept) // NEWFACTS_SAMPLE_N)
        out["sample"] = kept[::step][:NEWFACTS_SAMPLE_N]
    return out


def report_from_rows(raw_rows: list, session: str | None = None, ttfw_path: str | None = None) -> dict:
    """The one implementation of every accuracy number. ``raw_rows`` is a user's stored list; ``session`` cuts it to one season. A row that is not a dict, or whose
    ``sentencesCut`` / ``cutsByGuard`` counts are not whole non-negative numbers, is an unreadable row: it is skipped and counted in ``unreadableRows``."""
    rows: list[dict] = []
    unreadable = 0
    for e in raw_rows:
        if not isinstance(e, dict):
            if session is None:  # a junk row belongs to no season
                unreadable += 1
            continue
        if session is not None and str(e.get("session") or "") != session:
            continue
        cuts = e.get("sentencesCut")
        by = e.get("cutsByGuard")
        if (cuts is not None and strict_count(cuts) is None) or (by is not None and (not isinstance(by, dict) or any(strict_count(v) is None for v in by.values()))):
            unreadable += 1
            continue
        rows.append(e)
    n = len(rows)
    cuts = 0
    cut_replies = 0
    by_guard: dict[str, int] = {}
    for e in rows:
        c = strict_count(e.get("sentencesCut")) or 0
        cuts += c
        cut_replies += 1 if c else 0
        for g, v in (e.get("cutsByGuard") or {}).items():
            by_guard[str(g)] = by_guard.get(str(g), 0) + (strict_count(v) or 0)

    def _belts(e):
        return [str(b) for b in (e.get("beltsFired") or {})] if isinstance(e.get("beltsFired"), dict) else []

    def _counters(e):
        return [str(b) for b in (e.get("counters") or {})] if isinstance(e.get("counters"), dict) else []

    # redo and the plain-line fallback are measurements in the row's own `counters` map; the older forced-tool fallback line is a belt and stays in `beltsFired`
    # ORW-1259: the cut ledger (every cut, by rule: count and characters) and the replies whose stored text and round texts disagreed at save
    ledger: dict[str, dict] = {}
    for e in rows:
        cl = e.get("cutLedger")
        if not isinstance(cl, dict):
            continue
        for rule, v in cl.items():
            nc, ch = (strict_count(v.get("cuts")), strict_count(v.get("chars"))) if isinstance(v, dict) else (None, None)  # never `n`: that is the turn count
            if nc is None or ch is None:
                continue
            o = ledger.setdefault(str(rule), {"cuts": 0, "chars": 0})
            o["cuts"] += nc
            o["chars"] += ch
    mismatches = ledger.get("round-text-mismatch", {}).get("cuts", 0)
    ledger_cuts = {r: v for r, v in sorted(ledger.items()) if r != "round-text-mismatch"}
    redo = sum(1 for e in rows if any(b.startswith(REDO_BELTS) for b in _counters(e)))
    asked = sum(1 for e in rows if "player-rewrite" in _counters(e))   # ORW-1275: the player asked for the reply again; reported, no target, never in the redo rate
    fb = sum(1 for e in rows if any(b.startswith(FALLBACK_LINE_BELT_PREFIXES) for b in _counters(e) + _belts(e)))
    unv = sum(1 for e in rows if any(UNVOICED_BELT_MARKER in b for b in _belts(e)))
    def _sum(name: str) -> int:
        return sum(strict_count((e.get("counters") or {}).get(name)) or 0 for e in rows if isinstance(e.get("counters"), dict))

    # ORW-1252 (Ryne 12-03): exits from the player's room the engine handed the narrator, and how many the reply voiced; mid-talk ones (the houseguest was in an active talk) separately, target 100%
    ex, exu, mt, mtu = _sum("exits-handed"), _sum("exits-unvoiced"), _sum("exits-midtalk"), _sum("exits-midtalk-unvoiced")
    # ORW-1273 (TC-0.14): arrivals into the player's room the engine handed over and the reply did not voice. With the exits this is the share of engine events in the room voiced the same turn (target 95%).
    arr, aru = _sum("arrivals-handed"), _sum("arrivals-unvoiced")
    # ORW-963: open pitches and offers (a standing deal offer, a vote pitch, an alliance pitch), each followed from when it first appears for a few replies; resolved = voiced or timed out
    ofo, ofv, ofu = _sum("offers-opened"), _sum("offers-voiced"), _sum("offers-unvoiced")
    ofk = {kind: _sum("offers-unvoiced:" + kind) for kind in ("deal-offer", "vote-pitch", "alliance-pitch")}
    slp, slu = _sum("sleep-events-handed"), _sum("sleep-events-unvoiced")  # ORW-1273: waking and falling asleep in the player's room
    evh, evu = ex + arr + slp + ofv + ofu, exu + aru + slu + ofu
    # ORW-1289 (TC-3.1 criterion 4): the reading call's turns, its fallbacks, and the p95 of its latency over the turns that made one (`reading-ms` is that turn's call time)
    rcalls, rfb = _sum("reading-calls"), _sum("reading-fallback")
    # ORW-1299 (TC-3.11): the shadow miss rate per extractor: turns the reading read where an extractor would have committed what the reading did not, over the shadowed turns that
    # the reading read. The card's removal gate is under 1% each, every one reviewed.
    sh_turns = max(0, _sum("shadow-turns") - _sum("shadow-read-failed"))  # a read that failed does not count as a clean turn
    sh_names = sorted({k[len("shadow-would:"):] for e in rows if isinstance(e.get("counters"), dict) for k in e["counters"] if k.startswith("shadow-would:")})
    def _turns_with(name: str) -> int:  # turns, not commits: a reply with two missed deals is one missed turn
        return sum(1 for e in rows if isinstance(e.get("counters"), dict) and strict_count(e["counters"].get(name)))
    shadow_miss = {n: {"turns": _turns_with("shadow-would:" + n), "rate": round(_turns_with("shadow-would:" + n) / sh_turns, 4) if sh_turns else None} for n in sh_names}
    judge_slips = {k[len("judge-slip:"):]: _sum(k) for k in sorted({k for e in rows if isinstance(e.get("counters"), dict) for k in e["counters"] if k.startswith("judge-slip:")})}  # ORW-1309
    judge_unc = {k[len("judge-uncaught:"):]: _sum(k) for k in sorted({k for e in rows if isinstance(e.get("counters"), dict) for k in e["counters"] if k.startswith("judge-uncaught:")})}
    ov_would = {k[len("overseer-would:"):]: _sum(k) for k in sorted({k for e in rows if isinstance(e.get("counters"), dict) for k in e["counters"] if k.startswith("overseer-would:")})}  # ORW-1310
    rms = sorted(v for v in ((e.get("counters") or {}).get("reading-ms") for e in rows if isinstance(e.get("counters"), dict)) if strict_count(v) is not None)
    # ORW-1270 (TC-0.11): replies the one check read, and of those the ones shown with a closed-fact contradiction
    checked, shown_wrong = _sum("one-check-ran"), _sum("contradiction-shown")
    med = median_ttfw_ms(ttfw_path) if ttfw_path else None
    move_days = move_shares_by_day(rows)
    # ORW-1249 dev season: the one check's results by rule (from the turn rows' counters), the turns that had any, and samples by row id (the row's ts, never text)
    counted_by: dict[str, int] = {}
    found_by: dict[str, int] = {}
    samples: list = []
    turns_counted = 0
    for e in rows:
        cs = e.get("counters") if isinstance(e.get("counters"), dict) else {}
        hit = []
        for k, v in cs.items():
            c = strict_count(v)
            if not c:
                continue
            for prefix, into in (("one-check-counted:", counted_by), ("one-check-found:", found_by)):
                if str(k).startswith(prefix):
                    rule = str(k)[len(prefix):]
                    into[rule] = into.get(rule, 0) + c
                    hit.append(rule)
        if hit:
            turns_counted += 1
            if len(samples) < SAMPLE_MAX:
                samples.append({"turnId": e.get("turnId"), "ts": e.get("ts"), "rules": sorted(set(hit))})
    # the first-word times over this season's own window (the rows' first to last stamp), when the rows carry stamps
    stamps = [e["ts"] for e in rows if strict_count(e.get("ts")) is not None]
    win = ttfw_percentiles(ttfw_path, min(stamps) / 1000.0 - 60, max(stamps) / 1000.0 + 60) if (ttfw_path and stamps) else {}
    whole = ttfw_percentiles(ttfw_path, min(stamps) / 1000.0 - 60, max(stamps) / 1000.0 + 60, field="whole_ms") if (ttfw_path and stamps) else {}  # ORW-1276
    held = ttfw_percentiles(ttfw_path, min(stamps) / 1000.0 - 60, max(stamps) / 1000.0 + 60, field="held_ms") if (ttfw_path and stamps) else {}  # ORW-1306: only rows that carry held_ms
    nf = newfacts_summary(newfacts_path(ttfw_path), min(stamps) / 1000.0 - 60, max(stamps) / 1000.0 + 60) if (ttfw_path and stamps) else newfacts_summary(None, 0, 0)
    counted, known = len(REMOVAL_SITES_COUNTED), len(REMOVAL_SITES_NOT_COUNTED) + len(REMOVAL_SITES_COUNTED)
    return {"turns": n,
            # ORW-1274 (TC-0.15): "not measured" until the offline classifier has read this season's replies
            "newFactsShare": nf["share"] if nf["share"] is not None else "not measured", "newFactsGoal": NEWFACTS_TARGET, "newFactsIntroduced": nf["introduced"],
            "newFactsRecorded": nf["recorded"], "newFactsReplies": nf["replies"], "newFactsUnderGoal": bool(nf["share"] is not None and nf["share"] < NEWFACTS_TARGET),
            "newFactsSample": nf["sample"], "newFactsByKind": nf["byKind"], "unreadableRows": unreadable,
            "sentencesCut": cuts, "repliesWithCuts": cut_replies, "cutsByGuard": by_guard,
            "cutLedgerByRule": ledger_cuts, "roundTextMismatches": mismatches,
            "removalSitesCounted": counted, "removalSitesKnown": known,
            "sentencesCutNote": f"counted at {counted} of {known} known removal sites",
            # ORW-1272 (TC-0.13): a turn given up for the one check's plain line is out of sync too
            "desyncTurns": sum(1 for e in rows if e.get("desyncDetected") is True or "fallback-line:one-check" in _counters(e)),
            "repliesChecked": checked, "contradictionsShown": shown_wrong if checked else "not measured",
            "redoTurns": redo, "redoRate": round(redo / n, 3) if n else None, "playerRewriteTurns": asked,
            "fallbackLineTurns": fb, "unvoicedEngineEventTurns": unv, "voicedRate": round((evh - evu) / evh, 3) if evh else "not measured", "voicedGoal": VOICED_TARGET, "voicedUnderGoal": bool(evh and (evh - evu) / evh < VOICED_TARGET),
            "voicedEventsHanded": evh, "voicedNote": "arrivals, exits, waking and falling asleep (same turn) and open pitches and offers (within a few replies)",
            "arrivalsHanded": arr, "arrivalsUnvoiced": aru, "sleepEventsHanded": slp, "sleepEventsUnvoiced": slu,
            "offersOpened": ofo, "offersVoiced": ofv, "offersUnvoiced": ofu, "offersUnvoicedByKind": ofk, "offersVoicedRate": round(ofv / (ofv + ofu), 3) if (ofv + ofu) else None,
            "blockUse": season_block_use(rows),  # ORW-1330 (TC-7.6): per data block, turns and items served and used (ALREADY USED reads as repeats)
            "exitsHanded": ex, "exitsUnvoiced": exu, "exitsVoicedRate": round((ex - exu) / ex, 3) if ex else None,
            "midTalkDepartures": mt, "midTalkUnvoiced": mtu, "midTalkVoicedRate": round((mt - mtu) / mt, 3) if mt else None,
            "shadowTurns": sh_turns, "shadowMiss": shadow_miss, "overseerWouldPull": ov_would, "judgeSlips": judge_slips, "judgeUncaught": judge_unc,
            "readingCalls": rcalls, "readingFallbacks": rfb, "readingFallbackRate": round(rfb / rcalls, 3) if rcalls else None,
            "readingP95Ms": rms[min(len(rms) - 1, int(len(rms) * 0.95))] if rms else None,
            "ttfwMedianMs": med,
            "moveSharesByDay": move_days,
            "ttfwSeasonP50Ms": win.get("p50"), "ttfwSeasonP95Ms": win.get("p95"), "ttfwSeasonN": win.get("n", 0),
            "wholeReplySeasonP50Ms": whole.get("p50"), "wholeReplySeasonP90Ms": whole.get("p90"), "wholeReplySeasonN": whole.get("n", 0),
            # ORW-1306: the wait the hold-until-checked adds (first prose held -> checked reply delivered); null when no row carries it
            "heldAddedP50Ms": held.get("p50"), "heldAddedP90Ms": held.get("p90"), "heldAddedN": held.get("n", 0),
            # ORW-1306: structural zeros under the hold: a reply replaced on screen (a forwarded realign) and a second delivery of a held reply; both 0 in a normal run
            "screenReplaceRealign": _sum("screen-replace:realign"), "heldSecondDelivery": _sum("held-second-delivery"),
            "oneCheckCountedByRule": dict(sorted(counted_by.items())), "oneCheckFoundByRule": dict(sorted(found_by.items())),
            "oneCheckTurnsWithResults": turns_counted, "oneCheckPauseTurns": _sum("one-check-pause"),
            "oneCheckSamples": samples}


_TAIL_BYTES_PER_LINE = 128
SAMPLE_MAX = 40  # ORW-1249: at most this many sample row ids in a report


def ttfw_percentiles(path: str, since_s: float, until_s: float, max_lines: int = 20000, field: str = "ttfw_ms") -> dict:
    """{"n", "p50", "p90", "p95"} of ``field`` (``ttfw_ms``, or ``whole_ms`` for ORW-1276) over the timing lines stamped inside [since_s, until_s] (epoch seconds). {} when none. Never raises."""
    try:
        vals = []
        for ln in tail_lines(path, max_lines):
            try:
                d = json.loads(ln)
            except Exception:  # failsoft-ok: a torn line is skipped
                continue
            v, ts = d.get(field), d.get("ts")
            if isinstance(v, (int, float)) and not isinstance(v, bool) and isinstance(ts, (int, float)) and since_s <= ts <= until_s:
                vals.append(int(v))
        if not vals:
            return {}
        vals.sort()
        return {"n": len(vals), "p50": vals[len(vals) // 2], "p90": vals[min(len(vals) - 1, int(len(vals) * 0.90))], "p95": vals[min(len(vals) - 1, int(len(vals) * 0.95))]}
    except Exception:  # failsoft-ok: no timing file yet
        return {}


def tail_lines(path: str, max_lines: int) -> "list[bytes]":
    """The last ``max_lines`` complete lines of ``path``, reading only a bounded tail from the end."""
    want = max(1, int(max_lines)) * _TAIL_BYTES_PER_LINE
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        start = max(0, size - want)
        f.seek(start)
        data = f.read(size - start)
    lines = data.split(b"\n")
    if start > 0:
        lines = lines[1:]  # the first piece is a cut line
    return [ln for ln in lines if ln.strip()][-max_lines:]


def median_ttfw_ms(path: str, max_lines: int = 2000) -> Optional[int]:
    """The median ``ttfw_ms`` of the last ``max_lines`` timing lines (None when there are none), read from a bounded tail of the file. Never raises."""
    try:
        vals = []
        for ln in tail_lines(path, max_lines):
            try:
                v = json.loads(ln).get("ttfw_ms")
            except Exception:  # failsoft-ok: a torn line is skipped
                continue
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                vals.append(int(v))
        if not vals:
            return None
        vals.sort()
        m = len(vals) // 2
        return vals[m] if len(vals) % 2 else int(round((vals[m - 1] + vals[m]) / 2))
    except Exception:  # failsoft-ok: no timing file yet
        return None


def reports_all(data: Any, ttfw_path: str | None = None) -> list[tuple[str, str, dict]]:
    """``(user, season session, report)`` for every user and season in a loaded ledger map, oldest user key first; what the doctor prints."""
    out: list[tuple[str, str, dict]] = []
    if not isinstance(data, dict):
        return out
    for user in sorted(data, key=str):
        bucket = data[user]
        if not isinstance(bucket, list):
            continue
        sessions = sorted({str(e.get("session") or "") for e in bucket if isinstance(e, dict)})
        for sess in sessions:
            out.append((str(user), sess, report_from_rows(bucket, sess, ttfw_path)))
    return out


def missed_targets(r: dict) -> list[str]:
    """ORW-1269 (TC-0.10): the names of the contract measures this report misses, one short phrase each; empty when every measured one is met. A measure with nothing to measure yet
    (no events handed, no departures, no turns) is not a miss. New facts recorded (TC-0.15, ORW-1274) is a measure once the classifier has read the season's replies."""
    out: list[str] = []
    if r.get("sentencesCut", 0) > 0:
        out.append("sentences deleted from a shown reply: %d (target 0)" % r["sentencesCut"])
    cs = r.get("contradictionsShown")
    if strict_count(cs):
        out.append("replies shown contradicting a game fact: %d (target 0)" % cs)
    if r.get("desyncTurns", 0) > 0:
        out.append("turns flagged out of sync: %d (target 0)" % r["desyncTurns"])
    if r.get("voicedUnderGoal"):
        out.append("engine events voiced the same turn: %s (target %d%%)" % (_pct(r.get("voicedRate")), round(VOICED_TARGET * 100)))
    if r.get("newFactsUnderGoal"):
        out.append("new facts recorded: %s of %d introduced (target %d%%)" % (_pct(r.get("newFactsShare")), int(r.get("newFactsIntroduced") or 0), round(NEWFACTS_TARGET * 100)))
    mt = r.get("midTalkVoicedRate")
    if isinstance(mt, (int, float)) and not isinstance(mt, bool) and mt < MIDTALK_TARGET:
        out.append("mid-talk departures voiced: %s (target 100%%)" % _pct(mt))
    rr = r.get("redoRate")
    if isinstance(rr, (int, float)) and not isinstance(rr, bool) and rr >= REDO_MAX_RATE:
        out.append("replies written twice: %s of turns (target under %d%%)" % (_pct(rr), round(REDO_MAX_RATE * 100)))
    for name, v in sorted((r.get("shadowMiss") or {}).items()):  # ORW-1299: an extractor the reading left a miss rate of 1% or more is not yet safe to remove
        if name == "auto-alliance" or name.startswith("claim-commit:"):
            continue  # reported in the line, not gated: the reading has no comparable kind for them (see the design note)
        if isinstance(v.get("rate"), float) and v["rate"] >= SHADOW_MAX_RATE:
            out.append("shadow extractor %s missed by the reading on %s of read turns (target under %d%%)" % (name, _pct(v["rate"]), round(SHADOW_MAX_RATE * 100)))
    for lever, n in sorted((r.get("overseerWouldPull") or {}).items()):  # ORW-1310: the removal gate reads zero
        if n:
            out.append("overseer would have pulled %s on %d turns the turn itself did not handle (gate: 0)" % (lever, n))
    for dim, n in sorted((r.get("judgeUncaught") or {}).items()):  # ORW-1309: the judge's gate reads zero (after hand review of each)
        if n:
            out.append("the faithfulness judge (shadow) reported %s on %d turns the one check did not also find (gate: 0 correct ones)" % (dim, n))
    tw = r.get("ttfwSeasonP50Ms")
    if isinstance(tw, (int, float)) and not isinstance(tw, bool) and tw > TTFW_MAX_MS:
        out.append("time to first word: %.1fs median over %d turns (target %ds or less)" % (tw / 1000.0, int(r.get("ttfwSeasonN") or 0), TTFW_MAX_MS // 1000))
    return out


def save_season_files(rows: list, directory: str) -> int:
    """ORW-1269 (TC-0.10): write each season's report as `<directory>/<user>-<season>.json` (names reduced to letters, digits, dash and underscore); returns how many files were written."""
    os.makedirs(directory, exist_ok=True)
    n = 0
    for user, season, r in rows:
        name = re.sub(r"[^A-Za-z0-9_-]+", "_", "%s-%s" % (user, season or "none"))[:120]
        tmp = os.path.join(directory, "." + name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"user": user, "season": season, "report": {k: v for k, v in r.items() if k != "newFactsSample"}, "misses": missed_targets(r)}, fh, indent=1)
        os.replace(tmp, os.path.join(directory, name + ".json"))
        n += 1
        sample = r.get("newFactsSample") if isinstance(r, dict) else None
        if sample:  # ORW-1274: the replies a human checks the classification against, with each turn's records; a file of its own (the report file stays numbers and ids)
            stmp = os.path.join(directory, "." + name + ".newfacts.tmp")
            with open(stmp, "w", encoding="utf-8") as fh:
                json.dump({"user": user, "season": season, "share": r.get("newFactsShare"), "sample": sample}, fh, indent=1)
            os.replace(stmp, os.path.join(directory, name + ".newfacts-sample.json"))
    return n


def _pct(v: Any) -> str:
    return "%d%%" % round(v * 100) if isinstance(v, (int, float)) and not isinstance(v, bool) else "n/a"


def _format_base(user: str, season: str, r: dict) -> str:
    med = "%dms" % r["ttfwMedianMs"] if r["ttfwMedianMs"] is not None else "n/a"
    return ("accuracy %s season %s (%d turns): sentences cut %d (in %d replies; %s), out of sync %d, replies written twice %d, plain-line fallbacks %d, "
            "engine events not voiced %d (share voiced: %s, target 95%%%s; %s), exits voiced %s, pitches and offers voiced %s, mid-talk departures %d (voiced %s, target 100%%), median time to first word %s (all users), reading calls %d (fallbacks %s, p95 %s), unreadable rows %d, player-asked rewrites %d (no target), contradicting replies shown %s (of %d checked)"
            % (user, season or "-", r["turns"], r["sentencesCut"], r["repliesWithCuts"], r["sentencesCutNote"], r["desyncTurns"], r["redoTurns"],
               r["fallbackLineTurns"], r["unvoicedEngineEventTurns"], _pct(r["voicedRate"]) if r["voicedRate"] != "not measured" else "not measured",
               ", BELOW TARGET" if r.get("voicedUnderGoal") else "", r["voicedNote"], _pct(r.get("exitsVoicedRate")), _pct(r.get("offersVoicedRate")), r.get("midTalkDepartures", 0),
               _pct(r.get("midTalkVoicedRate")), med, r.get("readingCalls", 0), _pct(r.get("readingFallbackRate")),
               ("%dms" % r["readingP95Ms"]) if r.get("readingP95Ms") is not None else "n/a", r["unreadableRows"], r.get("playerRewriteTurns", 0), r.get("contradictionsShown", "not measured"), r.get("repliesChecked", 0)))


def _shadow_line(r: dict) -> str:
    """ORW-1299: the shadow miss rate per extractor (empty when no shadowed turn was read; the gate is under 1% each)."""
    n = r.get("shadowTurns") or 0
    if not n:
        return ""
    miss = r.get("shadowMiss") or {}
    parts = ["%s %s (%d)" % (k, "%.1f%%" % (v["rate"] * 100) if v.get("rate") is not None else "n/a", v["turns"]) for k, v in miss.items()]
    return ", shadow extractors over %d read turns: %s" % (n, "; ".join(parts) if parts else "no misses")


def _judge_line(r: dict) -> str:
    """ORW-1309: the shadowed faithfulness judge's slips, and how many the one check did not also find (empty when it reported none)."""
    sl = {k: v for k, v in (r.get("judgeSlips") or {}).items() if v}
    if not sl:
        return ""
    unc = r.get("judgeUncaught") or {}
    return ", judge slips (not found by the one check): " + "; ".join("%s %d (%d)" % (k, v, unc.get(k, 0)) for k, v in sorted(sl.items()))


def _overseer_line(r: dict) -> str:
    """ORW-1310: levers the shadowed overseer would have pulled (empty when none)."""
    w = {k: v for k, v in (r.get("overseerWouldPull") or {}).items() if v}
    return ", overseer would-pull: " + "; ".join("%s %d" % kv for kv in sorted(w.items())) if w else ""


def _stitch_gate_line(r: dict) -> str:
    """ORW-1306 (TC-4.7): the two figures of the stitch-removal gate in one place: sentences deleted from a shown reply (TC-0.12, target 0) and replies written twice (TC-0.16, target under 5%)."""
    rr = r.get("redoRate")
    cut, ok_cut = r.get("sentencesCut", 0), r.get("sentencesCut", 0) == 0
    n, rt = r.get("turns"), r.get("redoTurns")
    exact = (rt / n) if isinstance(n, int) and not isinstance(n, bool) and n > 0 and isinstance(rt, int) and not isinstance(rt, bool) else rr  # the gate reads the unrounded share: 5 in 101 is 4.95%, under 5%
    measured = isinstance(exact, (int, float)) and not isinstance(exact, bool)
    ok_redo = measured and exact < REDO_MAX_RATE
    return ", stitch gate (ORW-1306): sentences cut %d (target 0), replies written twice %s (target under %d%%): %s; screen replaces %d, second deliveries %d (both 0 under the hold)" % (
        cut, _pct(rr), round(REDO_MAX_RATE * 100), "NOT MEASURED" if not measured else "MET" if ok_cut and ok_redo else "NOT MET",
        r.get("screenReplaceRealign") or 0, r.get("heldSecondDelivery") or 0)


def _newfacts_line(r: dict) -> str:
    if r.get("newFactsShare") in (None, "not measured"):
        return "new facts recorded not measured"
    return "new facts recorded %s (%d of %d, target %d%%%s)" % (_pct(r["newFactsShare"]), r.get("newFactsRecorded", 0), r.get("newFactsIntroduced", 0),
                                                              round(NEWFACTS_TARGET * 100), ", BELOW TARGET" if r.get("newFactsUnderGoal") else "")


def format_line(user: str, season: str, r: dict) -> str:
    """The doctor's one line per season. ORW-1276 (TC-0.17) adds the message-to-whole-reply median and p90 (no threshold yet: it is set from the first measured week)."""
    whole = ("whole reply p50 %dms p90 %dms (%d turns)" % (r["wholeReplySeasonP50Ms"], r["wholeReplySeasonP90Ms"], r["wholeReplySeasonN"])
             if r.get("wholeReplySeasonP50Ms") is not None else "whole reply n/a")
    whole += (" (hold added p50 %dms p90 %dms, %d turns)" % (r["heldAddedP50Ms"], r["heldAddedP90Ms"], r.get("heldAddedN") or 0)  # ORW-1306
              if r.get("heldAddedP50Ms") is not None else " (hold added n/a)")
    return _format_base(user, season, r) + ", " + whole + ", " + _newfacts_line(r) + ", " + _move_line(r.get("moveSharesByDay") or []) + _shadow_line(r) + _stitch_gate_line(r) + _overseer_line(r) + _judge_line(r) + _block_line(r)


def _block_line(r: dict) -> str:
    """ORW-1330: ", block use (turns the reply used it / served): canon 3/10, ..., used 1/12 repeats"; nothing when no block was counted."""
    bu = r.get("blockUse") or {}
    parts = ["%s %d/%d%s" % (b, bu[b]["turnsUsed"], bu[b]["turns"], " repeats" if b in BLOCK_USE_REPEAT else "") for b in BLOCK_USE_IDS if b in bu]
    return (", block use (turns used/served): " + ", ".join(parts)) if parts else ""


def rows_since(data: Any, since_ms: int = 0) -> list:
    """ORW-1249 dev season: the ledger keeps the last 200 rows per user, so a long season is read in blocks. Every row stamped after ``since_ms``, each tagged with its user
    key. The rows are the ledger's own bounded, Vault-free shape (numbers, ids and rule names; no text)."""
    out = []
    for user, bucket in (data.items() if isinstance(data, dict) else ()):
        for e in bucket if isinstance(bucket, list) else ():
            if isinstance(e, dict) and (strict_count(e.get("ts")) or 0) > since_ms:
                out.append(dict(e, _user=str(user)))
    return out


def merge_blocks(blocks: list, ttfw_path: str | None = None) -> list[tuple[str, str, dict]]:
    """The season reports over several ``rows_since`` blocks: rows de-duplicated by (user, ts, turnId), then the ONE report per user and season."""
    seen, by_user = set(), {}
    for b in blocks:
        for e in b if isinstance(b, list) else ():
            if not isinstance(e, dict):
                continue
            k = (e.get("_user"), e.get("ts"), e.get("turnId"))
            if k in seen:
                continue
            seen.add(k)
            by_user.setdefault(str(e.get("_user")), []).append({x: y for x, y in e.items() if x != "_user"})
    for rows in by_user.values():
        rows.sort(key=lambda e: strict_count(e.get("ts")) or 0)
    return reports_all(by_user, ttfw_path)


def main(argv: list[str]) -> int:
    """``<ledger.json> [<ttfw.jsonl>]``: print one line per user and season. Reads only. Exit 1 when the ledger cannot be read as a map or is empty."""
    if len(argv) < 2:
        return 2
    if len(argv) > 2 and argv[1] == "--merge":  # ORW-1249: --merge <block.json>... [--ttfw <ttfw.jsonl>]: the season report over saved blocks
        files = [a for a in argv[2:] if not a.startswith("--")]
        tt = argv[argv.index("--ttfw") + 1] if "--ttfw" in argv and len(argv) > argv.index("--ttfw") + 1 else None
        files = [f for f in files if f != tt]
        blocks = []
        for f in files:
            with open(f, "r", encoding="utf-8") as fh:
                blocks.append(json.load(fh))
        print(json.dumps([{"user": u, "season": s, "report": r} for u, s, r in merge_blocks(blocks, tt)], indent=1))
        return 0
    ledger = argv[1]
    ttfw = argv[2] if len(argv) > 2 and not argv[2].startswith("--") else os.path.join(os.path.dirname(os.path.abspath(ledger)), "ttfw.jsonl")
    try:
        with open(ledger, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:  # failsoft-ok: the caller prints "unavailable"
        return 1
    if "--rows-since" in argv:  # ORW-1249: one block of rows (numbers, ids, rule names) for merge_blocks
        i = argv.index("--rows-since")
        print(json.dumps(rows_since(data, int(argv[i + 1]) if len(argv) > i + 1 else 0)))
        return 0
    rows = reports_all(data, ttfw)
    if "--save" in argv:  # ORW-1269: --save <dir>: one file per user and season, `<dir>/<user>-<season>.json`, numbers and row ids only; written whole by rename, so a reader never sees half a file
        i = argv.index("--save")
        if len(argv) <= i + 1:
            return 2
        return 0 if save_season_files(rows, argv[i + 1]) or not rows else 1
    if "--misses" in argv:  # ORW-1269: one line per season that misses a target, `MISS <user> season <s>: <a>; <b>`; exit 3 when any, 0 when none, 1 when there is nothing to read
        missed = False
        for user, season, r in rows:
            m = missed_targets(r)
            if m:
                missed = True
                print("MISS %s season %s: %s" % (user, season or "-", "; ".join(m)))
        return 3 if missed else (0 if rows else 1)
    if "--json" in argv:  # ORW-1249: the whole report per user and season, numbers and row ids only
        print(json.dumps([{"user": u, "season": s, "report": {k: v for k, v in r.items() if k != "newFactsSample"}} for u, s, r in rows], indent=1))
        return 0 if rows else 1
    for user, season, r in rows:
        print(format_line(user, season, r))
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
