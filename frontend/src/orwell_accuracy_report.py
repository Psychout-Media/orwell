"""ORW-1252: the season accuracy report, the ONE implementation of every accuracy number.

Standard library only. It imports nothing from the app (no ``src``, no ``core``), opens no database, and only READS the ledger file (and the timing file),
so the doctor can run it by file path with an isolated interpreter (``python3 -I orwell_accuracy_report.py <ledger.json> [<ttfw.jsonl>]``) as any user, on a stopped
service, and leave nothing behind. The app's ``orwell_sync_ledger.accuracy_report`` calls ``report_from_rows`` here.
"""
from __future__ import annotations

import json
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
    "every other guard that calls guard_cuts.record_cut (refusal, fourth-wall, recital, leak-scrub, inline-planning, orphan-continuation, replay-round, replay-prefix, predisplay-withhold, "
    "predisplay-drop, speaker-turn-seam, aside-screen, headcount-wall, engine-count-wall, wrong-tally-sentence, early-claim-sentence, scene-breaker and the outcome guards)",
)
REMOVAL_SITES_NOT_COUNTED: tuple = ()  # ORW-1271: every removal site now feeds `sentencesCut` (the six above at their own site, the rest through `guard_cuts.record_cut`)


#: ORW-1273 (TC-0.14): the share of engine events in the player's room that must be voiced the same turn; below it the report line says so.
VOICED_TARGET = 0.95


def strict_count(v: Any) -> int | None:
    """A count as stored: an int that is not a bool and not negative. Anything else is None (unreadable), never coerced."""
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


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
            n, ch = (strict_count(v.get("cuts")), strict_count(v.get("chars"))) if isinstance(v, dict) else (None, None)
            if n is None or ch is None:
                continue
            o = ledger.setdefault(str(rule), {"cuts": 0, "chars": 0})
            o["cuts"] += n
            o["chars"] += ch
    mismatches = ledger.get("round-text-mismatch", {}).get("cuts", 0)
    ledger_cuts = {r: v for r, v in sorted(ledger.items()) if r != "round-text-mismatch"}
    redo = sum(1 for e in rows if any(b.startswith(REDO_BELTS) for b in _counters(e)))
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
    evh, evu = ex + arr + ofv + ofu, exu + aru + ofu
    # ORW-1289 (TC-3.1 criterion 4): the reading call's turns, its fallbacks, and the p95 of its latency over the turns that made one (`reading-ms` is that turn's call time)
    rcalls, rfb = _sum("reading-calls"), _sum("reading-fallback")
    rms = sorted(v for v in ((e.get("counters") or {}).get("reading-ms") for e in rows if isinstance(e.get("counters"), dict)) if strict_count(v) is not None)
    med = median_ttfw_ms(ttfw_path) if ttfw_path else None
    counted, known = len(REMOVAL_SITES_COUNTED), len(REMOVAL_SITES_COUNTED) + len(REMOVAL_SITES_NOT_COUNTED)
    return {"turns": n, "unreadableRows": unreadable,
            "sentencesCut": cuts, "repliesWithCuts": cut_replies, "cutsByGuard": by_guard,
            "cutLedgerByRule": ledger_cuts, "roundTextMismatches": mismatches,
            "removalSitesCounted": counted, "removalSitesKnown": known,
            "sentencesCutNote": f"counted at {counted} of {known} known removal sites",
            "desyncTurns": sum(1 for e in rows if e.get("desyncDetected") is True),
            "redoTurns": redo, "redoRate": round(redo / n, 3) if n else None,
            "fallbackLineTurns": fb, "unvoicedEngineEventTurns": unv, "voicedRate": round((evh - evu) / evh, 3) if evh else "not measured", "voicedGoal": VOICED_TARGET, "voicedUnderGoal": bool(evh and (evh - evu) / evh < VOICED_TARGET),
            "voicedEventsHanded": evh, "voicedNote": "arrivals and exits (same turn) and open pitches and offers (within a few replies); falling asleep, waking and production releases are not yet counted",
            "arrivalsHanded": arr, "arrivalsUnvoiced": aru,
            "offersOpened": ofo, "offersVoiced": ofv, "offersUnvoiced": ofu, "offersUnvoicedByKind": ofk, "offersVoicedRate": round(ofv / (ofv + ofu), 3) if (ofv + ofu) else None,
            "exitsHanded": ex, "exitsUnvoiced": exu, "exitsVoicedRate": round((ex - exu) / ex, 3) if ex else None,
            "midTalkDepartures": mt, "midTalkUnvoiced": mtu, "midTalkVoicedRate": round((mt - mtu) / mt, 3) if mt else None,
            "readingCalls": rcalls, "readingFallbacks": rfb, "readingFallbackRate": round(rfb / rcalls, 3) if rcalls else None,
            "readingP95Ms": rms[min(len(rms) - 1, int(len(rms) * 0.95))] if rms else None,
            "ttfwMedianMs": med}


_TAIL_BYTES_PER_LINE = 128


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


def _pct(v: Any) -> str:
    return "%d%%" % round(v * 100) if isinstance(v, (int, float)) and not isinstance(v, bool) else "n/a"


def format_line(user: str, season: str, r: dict) -> str:
    med = "%dms" % r["ttfwMedianMs"] if r["ttfwMedianMs"] is not None else "n/a"
    return ("accuracy %s season %s (%d turns): sentences cut %d (in %d replies; %s), out of sync %d, replies written twice %d, plain-line fallbacks %d, "
            "engine events not voiced %d (share voiced: %s, target 95%%%s; %s), exits voiced %s, pitches and offers voiced %s, mid-talk departures %d (voiced %s, target 100%%), median time to first word %s (all users), reading calls %d (fallbacks %s, p95 %s), unreadable rows %d"
            % (user, season or "-", r["turns"], r["sentencesCut"], r["repliesWithCuts"], r["sentencesCutNote"], r["desyncTurns"], r["redoTurns"],
               r["fallbackLineTurns"], r["unvoicedEngineEventTurns"], _pct(r["voicedRate"]) if r["voicedRate"] != "not measured" else "not measured",
               ", BELOW TARGET" if r.get("voicedUnderGoal") else "", r["voicedNote"], _pct(r.get("exitsVoicedRate")), _pct(r.get("offersVoicedRate")), r.get("midTalkDepartures", 0),
               _pct(r.get("midTalkVoicedRate")), med, r.get("readingCalls", 0), _pct(r.get("readingFallbackRate")),
               ("%dms" % r["readingP95Ms"]) if r.get("readingP95Ms") is not None else "n/a", r["unreadableRows"]))


def main(argv: list[str]) -> int:
    """``<ledger.json> [<ttfw.jsonl>]``: print one line per user and season. Reads only. Exit 1 when the ledger cannot be read as a map or is empty."""
    if len(argv) < 2:
        return 2
    ledger = argv[1]
    ttfw = argv[2] if len(argv) > 2 else os.path.join(os.path.dirname(os.path.abspath(ledger)), "ttfw.jsonl")
    try:
        with open(ledger, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:  # failsoft-ok: the caller prints "unavailable"
        return 1
    rows = reports_all(data, ttfw)
    for user, season, r in rows:
        print(format_line(user, season, r))
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
