"""ORW-1679: the narrator places the present in the wrong part of the day ("the pale morning light lies along the deck" at 5:45pm). The older screen (`part_of_day_conflict` in
`predisplay_check.py`, a phrase list that only fired for the night bands) was retired when this rule went live; it asks the utility model what the narration's present-tense light and part of day MEAN and
compares that with NOW (the engine's part of day and clock). It is `speech-clock`'s sibling for the narrator's own words outside quotation marks, and it reuses that rule's helpers, its
measured set runner and its ops-file trigger (`one_check_speech_run`, set `narration`).

COUNT-ONLY until measured (precision at least 0.9, recall at least 0.75, p95 at most 1.2 s): while it counts it makes NO model call on a player turn; the call runs only in the
measurement, or once the rule is live (named in `game_one_check_go_live_rules`). Live, it asks for one rewrite and never by itself becomes the plain line, and it is held to the fact
judge's allowed rewrite share. Any failure is no finding. Nothing of the reply is logged."""
from __future__ import annotations

import asyncio
import contextvars
import logging
import threading
import time
from collections import deque
from typing import Optional

from src import one_check
from src.one_check_rules import speech_clock as sc

logger = logging.getLogger(__name__)

RULE = "narration-time"
TOOL_NAME = "reportNarratedTime"
TOOL_CHOICE = {"type": "function", "function": {"name": TOOL_NAME}}
MAX_TOKENS = 200
MAX_ITEMS = 6

PROMPT = (
    "You check a Big Brother narrator's reply against the true time of day. You are given NOW (the true part of the day and clock) and the reply's numbered sentences. Judge only the "
    "narrator's own words outside quotation marks. Report a sentence when it places the PRESENT moment in a part of the day that cannot be true at NOW: the light or sky of this "
    "moment (morning light, afternoon sun, evening glow, dusk, night dark, dawn), how far along the day is, or a meal or bedtime that is near. Do not report: a past or later moment, a "
    "memory, a plan, a hypothetical, a question; words inside quotation marks; a loose phrase that fits NOW; a houseguest's name; an idiom or a figure of speech. A sentence that only "
    "wonders about or asks about a time of day, or uses a time word figuratively for something that is not the light or the hour, states no present time. If unsure, do not "
    "report. Report with the tool only; an empty list when there is nothing.")

TOOL = {"type": "function", "function": {
    "name": TOOL_NAME,
    "description": "The sentences whose present-tense time of day cannot be true at NOW (an empty list when none).",
    "parameters": {"type": "object", "properties": {"sentences": {"type": "array", "maxItems": MAX_ITEMS, "items": {
        "type": "object", "properties": {"sentence": {"type": "integer", "minimum": 1}}, "required": ["sentence"]}}}, "required": ["sentences"]}}}

_lock = threading.Lock()
_TURNS: "deque[bool]" = deque(maxlen=100)
# The measurement's override, per task (live turns never see it): (endpoint, call). Set => the rule runs whatever its mode.
OVERRIDE: "contextvars.ContextVar[Optional[tuple]]" = contextvars.ContextVar("narration_time_override", default=None)


def _outside_quotes_sentences(text: str) -> "tuple[list, dict]":
    """(number, offset, sentence) for each sentence, with the words inside quotation marks cut out, so only the narrator's own words are read. Sentences left empty are dropped."""
    from src.one_check_rules.outcome import _sentences
    from src.predisplay_check import _outside_quotes, quote_open_after
    out = []
    for i, off, s in _sentences(text):
        if not s.strip():
            continue
        bare = _outside_quotes(s, quote_open_after(text[:off]))
        if bare.strip():
            out.append((i, off, bare, s))
    return [(i, off, s) for i, off, _bare, s in out], {i: bare for i, _o, bare, _s in out}


async def read_narration(text: str, sheet: str, *, owner=None) -> "Optional[list[tuple[int, int, str]]]":
    """[(sentence number, offset, sentence)] the model reports, or None when it could not read (fail-open)."""
    from src.one_check_rules.fact_judge import _cost, timeout_s
    import asyncio
    sents, bare = await asyncio.to_thread(_outside_quotes_sentences, text)  # the split of a long reply is CPU work: off the event loop (ORW-1493)
    if not sents:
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
            sc._note_error("no-utility-model")
            return None
        body = f"NOW: {sheet}\n\nREPLY:\n" + "\n".join(f"({i}) {' '.join(bare[i].split())}" for i, _o, _s in sents)
        usage: dict = {}
        t0 = time.monotonic()
        with sc._lock:
            sc._STATS["calls"] += 1
        calls = await asyncio.wait_for(call(url, model, [{"role": "system", "content": PROMPT}, {"role": "user", "content": body}], [TOOL], tool_choice=TOOL_CHOICE,
                                            temperature=0.0, max_tokens=MAX_TOKENS, headers=headers, timeout=max(timeout_s(), 5.0), usage_out=usage), timeout_s())
    except asyncio.CancelledError:
        raise
    except Exception as e:  # failsoft-ok: no reading is no finding
        sc._note_error("timeout" if isinstance(e, asyncio.TimeoutError) else type(e).__name__)
        return None
    cost = _cost(model, usage)
    with sc._lock:
        sc._STATS["ok"] += 1
        sc._STATS["ms"].append((time.monotonic() - t0) * 1000.0)
        sc._STATS["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
        sc._STATS["completion_tokens"] += int(usage.get("completion_tokens") or 0)
        if cost is None:
            sc._STATS["cost_unknown"] += 1
        else:
            sc._STATS["cost_usd"] += cost
    by_no = {i: (off, s) for i, off, s in sents}
    out, seen = [], set()
    for c in calls or []:
        if (c or {}).get("name") != TOOL_NAME:
            continue
        for it in ((c.get("arguments") or {}).get("sentences") or [])[:MAX_ITEMS]:
            n = it.get("sentence") if isinstance(it, dict) else None
            if type(n) is int and n in by_no and n not in seen:
                seen.add(n)
                out.append((n, by_no[n][0], by_no[n][1]))
    return out


def _over_rate() -> bool:
    from src.one_check_rules.fact_judge import max_rewrite_rate
    with _lock:
        n, hits = len(_TURNS), sum(_TURNS)
    return n >= 20 and hits / n > max_rewrite_rate()


def live() -> bool:
    return one_check.rule_mode(RULE) != one_check.MODE_COUNT


async def judge_hits(text: str, snap: dict, ctx):
    measuring = OVERRIDE.get() is not None
    if getattr(ctx, "attempt", 0) or not (measuring or live()):  # counting makes no call; one rewrite is all a finding asks for
        return []
    sheet = sc.now_sheet(snap)
    if not sheet:
        return []
    got = await read_narration(text, sheet, owner=getattr(ctx, "owner", None))
    if got is None:
        return []
    hits = [one_check.Hit(n, (off, off + len(s)), s.strip(), key="part_of_day", source=("timeOfDay", "clockLabel")) for n, off, s in got]
    if measuring:
        return hits
    held = bool(hits) and _over_rate()
    with _lock:
        _TURNS.append(bool(hits))
    return [] if held else hits


def reset_stats() -> None:
    with _lock:
        _TURNS.clear()


def register() -> None:
    one_check.register_rule(RULE, "part-of-day", judge_hits, mode=one_check.MODE_COUNT)  # ORW-1679: count-only until measured
