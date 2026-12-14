"""ORW-1309 (TC-4.9): the persona half of the one check. Does a houseguest speak or act out of their public voice?

This is the family the faithfulness judge called `persona`, moved into the one check so the judge can leave. The facts are only the PUBLIC card of each houseguest the reply names:
their archetype, demeanor and strategy style, as the roster shows them. The utility model reads the numbered sentences against the numbered card lines at temperature 0 with its tool
choice forced, and may answer only with sentence and card-line numbers. A houseguest is out of voice when a sentence has them say or do what their card flatly rules out (a hushed,
watchful houseguest holding forth in a loud speech; a warm, loyal one cruel with no cause shown). Not a fault: a houseguest changing, being provoked, joking, lying, or acting in a
way their card does not speak to. The correction is the card line itself, never the model's words.

`once` mode (one rewrite, never by itself the plain line). Any failure (off, no model, timeout, error) is no finding. The setting `game_one_check_persona_judge` wins when set; unset, it
runs on a non-production deployment only (ships-off: ORW-1309 production keeps the active faithfulness judge, which covers persona, until the gate reads 0). Nothing of the reply or the
cards is logged."""
from __future__ import annotations

import asyncio
import logging
import time

from src import one_check

logger = logging.getLogger(__name__)

RULE = "persona-judge"
TOOL_NAME = "reportOutOfVoice"
MAX_TOKENS = 200
MAX_CARDS = 8
_LINE_CHARS = 300

PROMPT = (
    "You check a narrator's reply in a Big Brother game against each houseguest's PUBLIC card. You are given numbered CARD lines and the reply's numbered sentences. Report a sentence "
    "only when it has a houseguest say or do something their card flatly rules out: a hushed, watchful or reserved houseguest holding forth loudly; a warm, loyal one cruel or "
    "scheming with no cause in the reply; a blunt one suddenly coy. NOT a fault: a houseguest provoked, cornered, joking, drunk on the moment, lying or acting a part; a change the "
    "reply shows happening; anything the card does not speak to; the player's own words. If unsure, do not report. Report with the tool only; an empty list when nobody is out of voice.")

TOOL = {"type": "function", "function": {
    "name": TOOL_NAME,
    "description": "The sentences where a houseguest is out of voice (an empty list when none).",
    "parameters": {"type": "object", "properties": {"outOfVoice": {"type": "array", "maxItems": 6, "items": {
        "type": "object", "properties": {"sentence": {"type": "integer", "minimum": 1}, "card": {"type": "integer", "minimum": 1}},
        "required": ["sentence", "card"]}}}, "required": ["outOfVoice"]}}}


def enabled() -> bool:
    """An explicit `game_one_check_persona_judge` wins; unset, on when the deployment is not production. Fail-closed: any trouble means off."""
    try:
        from src.settings import get_setting
        v = get_setting("game_one_check_persona_judge", None)
        if isinstance(v, bool):
            return v
        from src.orwell_image_spend import is_prod
        return not is_prod()
    except Exception:  # failsoft-ok: the family stays off
        return False


def _line(s: str) -> str:
    return " ".join(str(s).split())[:_LINE_CHARS]


def voice_lines(snap, text: str) -> "list[str]":
    """One line per houseguest the reply names, from the PUBLIC roster card's archetype, demeanor and strategy style only. [] when none is named or the card has none of them."""
    out = []
    first = lambda n: str(n).split()[0] if str(n).split() else ""  # noqa: E731
    for h in [h for h in ((snap or {}).get("house") or []) if isinstance(h, dict) and h.get("name") and h.get("id") != "player"]:
        if first(h["name"]) and first(h["name"]) in text:
            bits = [f"{label} {h[k]}" for k, label in (("archetype", "plays as"), ("demeanor", "is"), ("strategyStyle", "strategy:")) if h.get(k)]
            if bits:
                out.append(_line(f"{h['name']}: " + "; ".join(bits)))
    return out[:MAX_CARDS]


async def judge_hits(text: str, snap: dict, ctx):
    if getattr(ctx, "attempt", 0) or not enabled():  # one rewrite is all a texture finding asks for
        return []
    cards = voice_lines(snap, text)
    if not cards:
        return []
    from src.one_check_rules.fact_judge import _count_turn, _sentences, timeout_s
    sents = {i: (off, s) for i, off, s in _sentences(text) if s.strip()}
    if not sents:
        return []
    try:
        from src.endpoint_resolver import resolve_endpoint
        from src.llm_core import llm_tool_call_async as call
        url, model, headers = resolve_endpoint("utility", owner=ctx.owner)
        if not url or not model:
            return []
        _count_turn(ctx.owner, "persona-judge-turns")
        body = ("CARDS:\n" + "\n".join(f"({k}) {c}" for k, c in enumerate(cards, 1))
                + "\n\nREPLY:\n" + "\n".join(f"({i}) {' '.join(s.split())}" for i, (_o, s) in sents.items()))
        calls = await asyncio.wait_for(call(url, model, [{"role": "system", "content": PROMPT}, {"role": "user", "content": body}], [TOOL],
                                            tool_choice={"type": "function", "function": {"name": TOOL_NAME}}, temperature=0.0,
                                            max_tokens=MAX_TOKENS, headers=headers, timeout=max(timeout_s(), 5.0)), timeout_s())
    except asyncio.CancelledError:
        raise
    except Exception as e:  # failsoft-ok: no verdict is no finding; the reply is the story as written
        logger.info("[one-check] persona judge unavailable: %s", type(e).__name__)
        _count_turn(ctx.owner, "persona-judge-timeout" if isinstance(e, asyncio.TimeoutError) else "persona-judge-error")
        return []
    hits, seen = [], set()
    for c in calls or []:
        if (c or {}).get("name") != TOOL_NAME:
            continue
        for it in ((c.get("arguments") or {}).get("outOfVoice") or [])[:6]:
            n, k = (it.get("sentence"), it.get("card")) if isinstance(it, dict) else (None, None)
            if type(n) is int and type(k) is int and n in sents and 1 <= k <= len(cards) and n not in seen:
                seen.add(n)
                off, s = sents[n]
                hits.append(one_check.Hit(n, (off, off + len(s)), s.strip(), subject=cards[k - 1], source=("persona",)))
    return hits


def register() -> None:
    one_check.register_rule(RULE, "persona", judge_hits, mode=one_check.MODE_ONCE)
