#!/usr/bin/env python3
"""ORW-1032: the repeats-and-tics report. READ-ONLY; AGGREGATES ONLY.

For each stored assistant reply in a time window (app.db chat_messages, think blocks removed) it counts:
  * tics: for each stage-direction tic in a fixed list (numbered T1..T8 in the output; the legend is the TICS table below), how many replies carry it and how many times it
    occurs, as a share of the replies seen;
  * repeats: statements (not questions) of at least 8 words that repeat, word for word or nearly (token overlap at least 0.8), a sentence of an EARLIER reply in the same session; counted per
    reply and in total, with a split for replies within the last 5 of the session (a repeat close by reads as a tic or a loop) and further back (a story retold);
  * re-asked questions: a question sentence (ending "?", at least 5 words) that nearly repeats a question of one of the 3 previous replies in the same session.
It prints ONE JSON object of counts and shares. It NEVER prints, logs or writes any message text, name or id; it never reads settings, keys or environment files; it opens
app.db read-only (sqlite URI mode=ro). Run it on a copy of the data directory, or on the live file (it never writes).

  python3 frontend/scripts/repeat_tic_report.py --db data/app.db [--since 2026-12-01T00:00] [--until ...]
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys

sys.path.insert(0, __import__("os").path.dirname(__file__))
from reply_loss_report import _guard_path, _ms, narration, norm  # noqa: E402  (the same guards and window parsing as the reply-loss report)

# The stage-direction tics the 11-26 audit counted (A2), plus their nearest kin. The OUTPUT names each by a numbered id only (T1..T8), never a phrase: the legend lives here, in the source.
TICS: dict = {
    "T1":  # a delivery tag: says it flat / evenly / plainly / quietly
     re.compile(r"\b(?:says?|said|saying|asks?|asked|answers?|answered|replies|replied|adds?|added)\s+(?:it\s+|this\s+|that\s+)?(?:flat(?:ly)?|even(?:ly)?|plain(?:ly)?|quiet(?:ly)?)\b", re.I),
    "T2":  # flat
     re.compile(r"\bflat(?:ly)?\b", re.I),
    "T3":  # eyebrows / brows
     re.compile(r"\b(?:eyebrows?|brows?)\b", re.I),
    "T4":  # arms crossed or folded
     re.compile(r"\barms?\s+(?:crossed|folded)\b|\b(?:crosses|crossed|folds|folded)\s+(?:his|her|their)\s+arms\b", re.I),
    "T5":  # a beat
     re.compile(r"\ba\s+beat\b", re.I),
    "T6":  # jaw
     re.compile(r"\bjaw\b", re.I),
    "T7":  # does not look up
     re.compile(r"\b(?:doesn['’]t|does\s+not|didn['’]t|without)\s+look(?:ing)?\s+up\b", re.I),
    "T8":  # shrug
     re.compile(r"\bshrug(?:s|ged|ging)?\b", re.I),
}
_SENT = re.compile(r"[^.!?\n]+[.!?]*")
_WORD = re.compile(r"[a-z0-9']+")
REPEAT_MIN_WORDS = 8
QUESTION_MIN_WORDS = 5
NEAR = 0.8
CLOSE_REPLIES = 5
QUESTION_LOOKBACK = 3


def _sentences(text: str) -> list:
    return [s for s in (norm(m.group(0)) for m in _SENT.finditer(text or "")) if s]


def _tokens(s: str) -> frozenset:
    return frozenset(_WORD.findall(s.lower()))


def _near(a: frozenset, b: frozenset) -> bool:
    return bool(a) and bool(b) and len(a & b) / len(a | b) >= NEAR


def report(db: str, since: str | None = None, until: str | None = None) -> dict:
    s_ms, u_ms = _ms(since), _ms(until)
    con = sqlite3.connect(f"file:{_guard_path(db)}?mode=ro", uri=True)
    try:
        rows = con.execute("SELECT session_id, role, content, timestamp FROM chat_messages ORDER BY session_id, COALESCE(seq, 0), timestamp").fetchall()
    finally:
        con.close()
    out = {"replies": 0, "sessions": 0,
           "tics": {k: {"replies": 0, "occurrences": 0, "replyShare": 0.0} for k in TICS},
           "repeats": {"repliesWithRepeat": 0, "repeatedSentences": 0, "close": 0, "far": 0},
           "reasked": {"repliesWithReask": 0, "questions": 0}}
    history: dict = {}  # session -> list of (sentence token sets of sentences >= REPEAT_MIN_WORDS, question token sets)
    seen_sessions: set = set()
    for sid, role, content, ts in rows:
        if role != "assistant":
            continue
        t = _ms(ts)
        text = narration(content or "")
        sents = _sentences(text)
        long_sents = [_tokens(s) for s in sents if not s.endswith("?") and len(_WORD.findall(s.lower())) >= REPEAT_MIN_WORDS]  # a question is counted as re-asked, never twice
        questions = [_tokens(s) for s in sents if s.endswith("?") and len(_WORD.findall(s.lower())) >= QUESTION_MIN_WORDS]
        past = history.setdefault(sid, [])
        in_window = t is not None and not (s_ms and t < s_ms) and not (u_ms and t > u_ms)
        if in_window:
            out["replies"] += 1
            if sid not in seen_sessions:
                seen_sessions.add(sid)
                out["sessions"] += 1
            for k, rx in TICS.items():
                n = len(rx.findall(text))
                if n:
                    out["tics"][k]["replies"] += 1
                    out["tics"][k]["occurrences"] += n
            reps = 0
            for st in long_sents:
                for back, (prev_long, _) in enumerate(reversed(past), 1):
                    if any(_near(st, p) for p in prev_long):
                        reps += 1
                        out["repeats"]["close" if back <= CLOSE_REPLIES else "far"] += 1
                        break
            if reps:
                out["repeats"]["repliesWithRepeat"] += 1
                out["repeats"]["repeatedSentences"] += reps
            asked = sum(1 for q in questions if any(_near(q, p) for _, prev_q in past[-QUESTION_LOOKBACK:] for p in prev_q))
            if asked:
                out["reasked"]["repliesWithReask"] += 1
                out["reasked"]["questions"] += asked
        past.append((long_sents, questions))  # replies before the window still count as history
    n = out["replies"] or 1
    for v in out["tics"].values():
        v["replyShare"] = round(v["replies"] / n, 3)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", required=True)
    ap.add_argument("--since")
    ap.add_argument("--until")
    a = ap.parse_args(argv)
    print(json.dumps(report(a.db, a.since, a.until), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
