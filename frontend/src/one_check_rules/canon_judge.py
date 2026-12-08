"""ORW-1315 (TC-5.5): the open-texture half of the one check. Does the reply contradict something already established?

The facts are only what the player has already heard or can see: the room's recorded details, what those here said about their own lives, the still-open promises, plans and offers
that matter to those here, and the PUBLIC cards of those here or named in the reply. The utility model reads the numbered sentences against the numbered facts at temperature 0 with
its tool choice forced, and may answer only with sentence and fact numbers. The correction is the established line itself, never the model's words.

Contradictions, not differences: the rule is `once` mode (one rewrite, never by itself the plain line), its findings are counted instead of acted on past the fact judge's allowed
rewrite share, and any failure (off, no model, timeout, error) is no finding. Closed game facts belong to the fact judge, not here. Setting `game_one_check_canon_judge` (on).
Nothing of the reply or the facts is logged."""
from __future__ import annotations

import asyncio
import contextvars
import logging
import threading
import time
from collections import deque
from typing import Optional

from src import one_check

logger = logging.getLogger(__name__)

RULE = "canon-judge"
SIDE = "canon"
TOOL_NAME = "reportClashes"
MAX_TOKENS = 200
MAX_ENTRIES, MAX_SAID, MAX_OPEN, MAX_CARDS = 12, 8, 6, 8
_LINE_CHARS = 300

PROMPT = (
    "You check a narrator's reply in a Big Brother game against what is ALREADY ESTABLISHED. You are given numbered FACTS and the reply's numbered sentences. Report a sentence only "
    "when it cannot be true at the same time as one fact: another material, colour or thing where the fact names one; another hometown, job or age; a houseguest's own past told "
    "another way; or an open promise, plan or offer said never to have been made, or put in another mouth. NOT a contradiction: new detail that fits (a cracked teak bench where "
    "teak benches are established); another object that could also be there; a change the reply shows happening (moved, broken, redecorated); a promise or plan broken, doubted or "
    "called off; a lie the story marks as a lie; a joke, guess, wish, question or conditional; anything the facts do not cover. Words in quotation marks count only when a houseguest "
    "speaks about their own life or the room. If unsure, do not report. Report with the tool only; an empty list when nothing is contradicted.")

TOOL = {"type": "function", "function": {
    "name": TOOL_NAME,
    "description": "The sentences that contradict a fact (an empty list when none).",
    "parameters": {"type": "object", "properties": {"contradictions": {"type": "array", "maxItems": 6, "items": {
        "type": "object", "properties": {"sentence": {"type": "integer", "minimum": 1}, "fact": {"type": "integer", "minimum": 1}},
        "required": ["sentence", "fact"]}}}, "required": ["contradictions"]}}}

_lock = threading.Lock()
_TURNS: "deque[bool]" = deque(maxlen=100)
# ORW-1531: the measurement's override, per task (live turns never see it): (endpoint, call, log). Set => the judge runs even when off, is never held to the rewrite share, and each
# call's time or failure class goes into `log` (`src/one_check_canon_run.py`).
OVERRIDE: "contextvars.ContextVar[Optional[tuple]]" = contextvars.ContextVar("canon_judge_override", default=None)


def enabled() -> bool:
    try:
        from src.settings import get_setting
        return bool(get_setting("game_one_check_canon_judge", True))
    except Exception:  # failsoft-ok: no settings store, the default stands
        return True


async def _read(owner):
    """The check's side read: the player's room, who is there, its recorded details, their own-life lines and the open entries. None when off or with no room."""
    if not enabled():
        return None
    from src import orwell_engine as oe
    wa = await oe.whereabouts(user=owner)
    room = wa.get("room") if isinstance(wa, dict) else None
    if not isinstance(room, str) or not room:
        return None
    view, open_ = await asyncio.gather(oe.room_canon_of(room, user=owner), oe.open_ledger_here(user=owner), return_exceptions=True)
    view = view if isinstance(view, dict) else {}
    return {"room": room, "present": [p.get("id") for p in wa.get("present") or [] if isinstance(p, dict)],
            "entries": view.get("entries") or [], "said": view.get("said") or [], "open": open_ if isinstance(open_, list) else []}


def _line(s: str) -> str:
    return " ".join(str(s).split())[:_LINE_CHARS]


def established_lines(snap, side, text: str) -> "list[str]":
    """The facts, from the side read and the PUBLIC roster cards (named fields only: nothing else of a card is ever read). [] without a side read."""
    if not isinstance(side, dict):
        return []
    house = {h.get("id"): h for h in ((snap or {}).get("house") or []) if isinstance(h, dict) and h.get("name")}

    def name(i):
        return "the player" if i == "player" else str((house.get(i) or {}).get("name") or "a houseguest")

    def rows(key, cap):
        return [e for e in side.get(key) or [] if isinstance(e, dict) and e.get("text")][-cap:]

    room = str(side.get("room") or "room").replace("-", " ")
    out = [f"In the {room}: {e['text']}" for e in rows("entries", MAX_ENTRIES)]
    out += [f"{name(e.get('npcId'))} said of their own life: {e['text']}" for e in rows("said", MAX_SAID)]
    out += [f"Still open ({e.get('kind') or 'promise'}) between {' and '.join(name(p) for p in e.get('parties') or [])}, said by {name(e.get('speaker'))}: {e['text']}"
            for e in rows("open", MAX_OPEN)]
    here = set(side.get("present") or [])
    for i, h in [(i, h) for i, h in house.items() if i != "player" and (i in here or str(h["name"]).split()[0] in text)][:MAX_CARDS]:
        facts = [f"{label} {h[k]}" for k, label in (("age", "age"), ("hometown", "from"), ("vocation", "works as")) if h.get(k)]
        if h.get("biography"):
            facts.append(str(h["biography"]))
        if facts:
            out.append(f"{h['name']}'s card: " + "; ".join(facts))
    return [_line(x) for x in out]


def _over_rate() -> bool:
    from src.one_check_rules.fact_judge import max_rewrite_rate
    with _lock:
        n, hits = len(_TURNS), sum(_TURNS)
    return n >= 20 and hits / n > max_rewrite_rate()


def reset() -> None:
    with _lock:
        _TURNS.clear()


async def judge_hits(text: str, snap: dict, ctx):
    ov = OVERRIDE.get()
    if getattr(ctx, "attempt", 0) or not (ov or enabled()):  # one rewrite is all a texture finding asks for: the rewrite is not judged again
        return []
    facts = established_lines(snap, ctx.side.get(SIDE), text)
    if not facts:
        return []
    from src.one_check_rules.fact_judge import _count_turn, _sentences, timeout_s
    sents = {i: (off, s) for i, off, s in _sentences(text) if s.strip()}
    if not sents:
        return []
    t0 = time.monotonic()
    try:
        if ov:
            (url, model, headers), call = ov[0], ov[1]
        else:
            from src.endpoint_resolver import resolve_endpoint
            from src.llm_core import llm_tool_call_async as call
            url, model, headers = resolve_endpoint("utility", owner=ctx.owner)
        if not url or not model:
            return []
        if not ov:
            _count_turn(ctx.owner, "canon-judge-turns")
        body = ("FACTS:\n" + "\n".join(f"({k}) {f}" for k, f in enumerate(facts, 1))
                + "\n\nREPLY:\n" + "\n".join(f"({i}) {' '.join(s.split())}" for i, (_o, s) in sents.items()))
        calls = await asyncio.wait_for(call(url, model, [{"role": "system", "content": PROMPT}, {"role": "user", "content": body}], [TOOL],
                                                           tool_choice={"type": "function", "function": {"name": TOOL_NAME}}, temperature=0.0,
                                                           max_tokens=MAX_TOKENS, headers=headers, timeout=max(timeout_s(), 5.0)), timeout_s())
    except asyncio.CancelledError:
        raise
    except Exception as e:  # failsoft-ok: no verdict is no finding; the reply is the story as written
        logger.info("[one-check] canon judge unavailable: %s", type(e).__name__)
        if not ov:
            _count_turn(ctx.owner, "canon-judge-timeout" if isinstance(e, asyncio.TimeoutError) else "canon-judge-error")
        if ov:
            ov[2].append("timeout" if isinstance(e, asyncio.TimeoutError) else type(e).__name__)
        return []
    if ov:
        ov[2].append((time.monotonic() - t0) * 1000.0)
    hits, seen = [], set()
    for c in calls or []:
        if (c or {}).get("name") != TOOL_NAME:
            continue
        for it in ((c.get("arguments") or {}).get("contradictions") or [])[:6]:
            n, k = (it.get("sentence"), it.get("fact")) if isinstance(it, dict) else (None, None)
            if type(n) is int and type(k) is int and n in sents and 1 <= k <= len(facts) and n not in seen:
                seen.add(n)
                off, s = sents[n]
                hits.append(one_check.Hit(n, (off, off + len(s)), s.strip(), subject=facts[k - 1], source=("canon",)))
    if ov:
        return hits
    held = bool(hits) and _over_rate()
    with _lock:
        _TURNS.append(bool(hits))
    return [] if held else hits


def register() -> None:
    one_check.register_side_reader(SIDE, _read)
    one_check.register_rule(RULE, "canon", judge_hits, mode=one_check.MODE_ONCE)  # acts by default; not on the go-live list, so an install's saved list cannot switch it off by omission
