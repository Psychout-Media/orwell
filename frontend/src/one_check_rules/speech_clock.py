"""ORW-1530: a houseguest cannot know the exact time (Ryne, 2026-12-06, recorded on ORW-1249): there are no clocks in the house.

- an exact clock time in a houseguest's speech is a finding, rewritten to a loose time;
- a hedged guess of the hour now is fine within about an hour of the game clock (`TOLERANCE_MIN`);
- a loose phrase about the present time must fit the time of day.

The utility model reads the meaning (temperature 0, tool choice forced) and answers only with a sentence number, one of three fixed kinds and, for a guess, the hour guessed.
The arithmetic of a guess is done here, against the engine clock. A report on a sentence with no quoted speech is dropped (the narrator's own time belongs to `zero-clock`).
It is its own call, not a field of the fact judge's, so the judge's measured prompt is untouched.

COUNT-ONLY until measured on the labelled set (`src/one_check_speech_run.py`, at least 90% precision). While it counts it makes NO model call on a player turn: the call runs
only in the measurement, or once the rule is live (named in `game_one_check_go_live_rules`, or registered in `once` mode). Live, it asks for one rewrite and never by itself
becomes the plain line, it is held to the fact judge's allowed rewrite share, and the older clock screens leave quoted speech to it (`owns_speech`).
Any failure is no finding. Nothing of the reply is logged."""
from __future__ import annotations

import asyncio
import contextvars
import logging
import re
import threading
import time
from collections import deque
from typing import Optional

from src import one_check

logger = logging.getLogger(__name__)

RULE = "speech-clock"
TOOL_NAME = "reportSpokenTimes"
TOOL_CHOICE = {"type": "function", "function": {"name": TOOL_NAME}}
EXACT, GUESS, UNFIT = "exact-time", "guess-of-now", "wrong-time-of-day"
KINDS = (EXACT, GUESS, UNFIT)
TOLERANCE_MIN = 75  # "within about an hour": an hour, and a quarter hour of slack for a guess given as a whole hour
MAX_TOKENS = 250
MAX_ITEMS = 8

PROMPT = (
    "You check what houseguests SAY about the time in a Big Brother game. The house has no clocks or watches: nobody inside can know the exact time. You are given NOW (the true "
    "time, which the houseguests cannot see) and the reply's numbered sentences. Judge only words a character speaks aloud inside quotation marks, by their meaning. Report a "
    "sentence when the speaker:\n"
    "- exact-time: states a clock time as if known (the time now, or when something in the house happened or will happen), with no hedge;\n"
    "- guess-of-now: names an hour for NOW but makes clear it is only a guess or an approximation; give the hour guessed, and am or pm only if their words say which;\n"
    "- wrong-time-of-day: names no hour, but what they say about the present moment (the part of the day, how far along it is, which meal or bedtime is near) cannot be true "
    "at NOW.\n"
    "Do not report: times from life outside the house (a job, home, the past before the show); a hedged hour about an earlier or later moment; durations and counts; vote "
    "tallies, odds, scores, ages, days and weeks; an idiom, a joke or a figure of speech; a question; a loose phrase that fits NOW; a plan for a later part of the day or another "
    "day; the narrator's own words outside quotation marks. If unsure, do not report. Report with the tool only; an empty list when there is nothing.")

TOOL = {"type": "function", "function": {
    "name": TOOL_NAME,
    "description": "The sentences where a speaker's words about the time are to be reported (an empty list when none).",
    "parameters": {"type": "object", "properties": {"times": {"type": "array", "maxItems": MAX_ITEMS, "items": {
        "type": "object", "properties": {
            "sentence": {"type": "integer", "minimum": 1}, "kind": {"type": "string", "enum": list(KINDS)},
            "hour": {"type": "integer", "minimum": 0, "maximum": 23, "description": "guess-of-now only: the hour guessed"},
            "half": {"type": "string", "enum": ["am", "pm", "unsaid"], "description": "guess-of-now only"}},
        "required": ["sentence", "kind"]}}}, "required": ["times"]}}}

_lock = threading.Lock()
_TURNS: "deque[bool]" = deque(maxlen=100)
_STATS = {"calls": 0, "ok": 0, "errors": {}, "ms": deque(maxlen=500), "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0, "cost_unknown": 0}
# The measurement's override, per task (live turns never see it): (endpoint, call). Set => the rule runs whatever its mode.
OVERRIDE: "contextvars.ContextVar[Optional[tuple]]" = contextvars.ContextVar("speech_clock_override", default=None)

_LABEL_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*(am|pm)", re.IGNORECASE)  # the engine's own clock label (a fixed format, not wording)


def live() -> bool:
    return one_check.rule_mode(RULE) != one_check.MODE_COUNT


def owns_speech() -> bool:
    """True when this rule judges quoted clock talk, so the older pattern screens leave speech to it. Never raises (False: they act as before)."""
    try:
        from src.settings import get_setting
        return live() and bool(get_setting("game_one_check", False)) and bool(get_setting("game_hold_until_checked", False))
    except Exception:  # failsoft-ok: unsure means the older screens keep acting
        return False


def engine_minutes(label) -> Optional[int]:
    m = _LABEL_RE.match(label) if isinstance(label, str) else None
    if not m:
        return None
    return ((int(m.group(1)) % 12) + (12 if m.group(3).lower() == "pm" else 0)) * 60 + int(m.group(2))


def guess_is_off(hour, half, now_min: int) -> bool:
    """A hedged guess of the hour against the engine clock. With am/pm unsaid, the nearer reading counts."""
    if not isinstance(hour, int) or isinstance(hour, bool) or not 0 <= hour <= 23:
        return False  # no hour to compare: not a finding
    if hour > 12 or hour == 0:
        said, day = hour * 60, 1440
    elif half in ("am", "pm"):
        said, day = ((hour % 12) + (12 if half == "pm" else 0)) * 60, 1440
    else:
        said, day = (hour % 12) * 60, 720
    diff = abs(said - now_min % day) % day
    return min(diff, day - diff) > TOLERANCE_MIN


def now_sheet(snap: dict) -> Optional[str]:
    """What NOW is, from the check's one snapshot: the part of the day and the engine clock. None when the snapshot has neither."""
    s = snap if isinstance(snap, dict) else {}
    parts = []
    if isinstance(s.get("timeOfDay"), str) and s["timeOfDay"].strip():
        parts.append(s["timeOfDay"].strip().replace("-", " "))
    if engine_minutes(s.get("clockLabel")) is not None:
        parts.append("the clock reads " + s["clockLabel"].split(",")[0].strip())
    if s.get("earlyMorning") is True:
        parts.append("the house has not woken for the day yet")
    return ", ".join(parts) or None


def spoken(text: str) -> "tuple[list, set]":
    """(the reply's sentences as (number, offset, sentence), the numbers of those that carry quoted speech)."""
    from src.one_check_rules.outcome import _sentences
    from src.predisplay_check import _outside_quotes, quote_open_after
    sents = [x for x in _sentences(text) if x[2].strip()]
    said = {i for i, off, s in sents if _outside_quotes(s, quote_open_after(text[:off])) != s}
    return sents, said


def _note_error(kind: str) -> None:
    with _lock:
        _STATS["errors"][kind] = _STATS["errors"].get(kind, 0) + 1


async def read_times(text: str, sheet: str, *, owner=None) -> "Optional[list[tuple[int, int, str, dict]]]":
    """[(sentence number, offset, sentence, report)] the model gives on sentences with speech, or None when it could not read (fail-open). No speech => [] and no call."""
    from src.one_check_rules.fact_judge import _cost, timeout_s
    sents, said = spoken(text)
    if not said:
        return []
    ov = OVERRIDE.get()
    try:
        if ov is not None:
            (url, model, headers), call = ov
        else:
            from src.endpoint_resolver import resolve_endpoint
            from src.llm_core import llm_tool_call_async as call
            url, model, headers = resolve_endpoint("utility", owner=owner)
        if not url or not model:
            _note_error("no-utility-model")
            return None
        body = f"NOW: {sheet}\n\nREPLY:\n" + "\n".join(f"({i}) {' '.join(s.split())}" for i, _o, s in sents)
        usage: dict = {}
        t0 = time.monotonic()
        with _lock:
            _STATS["calls"] += 1
        calls = await asyncio.wait_for(call(url, model, [{"role": "system", "content": PROMPT}, {"role": "user", "content": body}], [TOOL], tool_choice=TOOL_CHOICE,
                                            temperature=0.0, max_tokens=MAX_TOKENS, headers=headers, timeout=max(timeout_s(), 5.0), usage_out=usage), timeout_s())
    except asyncio.CancelledError:
        raise
    except Exception as e:  # failsoft-ok: no reading is no finding
        _note_error("timeout" if isinstance(e, asyncio.TimeoutError) else type(e).__name__)
        return None
    cost = _cost(model, usage)
    with _lock:
        _STATS["ok"] += 1
        _STATS["ms"].append((time.monotonic() - t0) * 1000.0)
        _STATS["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
        _STATS["completion_tokens"] += int(usage.get("completion_tokens") or 0)
        if cost is None:
            _STATS["cost_unknown"] += 1
        else:
            _STATS["cost_usd"] += cost
    by_no = {i: (off, s) for i, off, s in sents}
    out = []
    for c in calls or []:
        if (c or {}).get("name") != TOOL_NAME:
            continue
        for it in ((c.get("arguments") or {}).get("times") or [])[:MAX_ITEMS]:
            n = it.get("sentence") if isinstance(it, dict) else None
            if type(n) is int and n in said and it.get("kind") in KINDS:
                out.append((n, by_no[n][0], by_no[n][1], it))
    return out


def _over_rate() -> bool:
    from src.one_check_rules.fact_judge import max_rewrite_rate
    with _lock:
        n, hits = len(_TURNS), sum(_TURNS)
    return n >= 20 and hits / n > max_rewrite_rate()


async def judge_hits(text: str, snap: dict, ctx):
    measuring = OVERRIDE.get() is not None
    if getattr(ctx, "attempt", 0) or not (measuring or live()):  # counting makes no call; one rewrite is all a finding asks for
        return []
    if not measuring:
        from src.zero_clocks import zero_clocks_on
        if not zero_clocks_on():  # a house with clocks may name the time
            return []
    sheet = now_sheet(snap)
    if not sheet:
        return []
    got = await read_times(text, sheet, owner=getattr(ctx, "owner", None))
    if got is None:
        return []
    now_min = engine_minutes((snap or {}).get("clockLabel"))
    hits, seen = [], set()
    for n, off, s, it in got:
        if it["kind"] == GUESS and (now_min is None or not guess_is_off(it.get("hour"), it.get("half"), now_min)):
            continue
        if n not in seen:
            seen.add(n)
            hits.append(one_check.Hit(n, (off, off + len(s)), s.strip(), key="part_of_day", source=("timeOfDay", "clockLabel")))
    if measuring:
        return hits
    held = bool(hits) and _over_rate()
    with _lock:
        _TURNS.append(bool(hits))
    return [] if held else hits


def stats() -> dict:
    """Counts and latencies only (no text)."""
    with _lock:
        ms = sorted(_STATS["ms"])
        return {"calls": _STATS["calls"], "ok": _STATS["ok"], "errors": dict(_STATS["errors"]),
                "p50Ms": round(ms[len(ms) // 2]) if ms else None, "p95Ms": round(ms[min(len(ms) - 1, int(len(ms) * 0.95))]) if ms else None,
                "promptTokens": _STATS["prompt_tokens"], "completionTokens": _STATS["completion_tokens"],
                "costUsd": round(_STATS["cost_usd"], 6), "costUnknownCalls": _STATS["cost_unknown"]}


def reset_stats() -> None:
    with _lock:
        _STATS.update(calls=0, ok=0, errors={}, prompt_tokens=0, completion_tokens=0, cost_usd=0.0, cost_unknown=0)
        _STATS["ms"].clear()
        _TURNS.clear()


def register() -> None:
    one_check.register_rule(RULE, "speech-clock", judge_hits, mode=one_check.MODE_COUNT)  # ORW-1530: count-only until measured
