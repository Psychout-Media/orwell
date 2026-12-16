"""ORW-1635: the knowledge wall's missing half. `knowledge-wall` rewrites a reply that QUOTES a fact the speaker does not hold; a houseguest who says the same fact in other
words passes. This rule asks the utility model, at temperature 0 with its tool forced, whether a numbered sentence states the MEANING of a numbered fact (the wall's own manifest:
the player's own knowledge, plus who holds each fact) as the knowledge of a houseguest who is not a holder of it. Never a phrase list: the model reads meaning; the code only decides what
may be asked and what an answer may count for.

Structural limits (code, not prompt): a sentence is asked about only when it voices a houseguest (`chat_helpers._stages_in_scene`) who is a non-holder of at least one manifest fact; a
verbatim recital is the wall's (skipped here, never double counted); the model's answer is two integers, each checked against what was sent AND against the holder test again, so
a houseguest who holds the fact, or who is not in the sentence, can never be reported. The model's words are never used or logged; the correction is the one the wall's rewrite already builds.

COUNT mode (it acts only when named in `game_one_check_go_live_rules`, after the labelled-precision gate: ORW-1635). Fail-open: off, no utility model, a timeout, an error or an unusable answer
return no hits (counted by class). Settings are the fact judge's (`game_one_check_judge`, `game_one_check_judge_timeout_s`). One call per reply at most, only when a sentence qualifies."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

from src import one_check
from src.one_check_rules import fact_judge as fj

logger = logging.getLogger(__name__)

RULE = "knowledge-paraphrase"
TOOL_NAME = "reportKnowledgeLeaks"
TOOL_CHOICE = {"type": "function", "function": {"name": TOOL_NAME}}
MAX_FACTS = 12
MAX_SENTENCES = 14
MAX_TOKENS = 160

PROMPT = (
    "You check a narrator's reply in a Big Brother game for leaks of what a houseguest cannot know. You are given FACTS, each with the houseguests who do NOT know it, and the reply's "
    "numbered sentences. Report a pair (sentence, fact) only when, in that sentence, a houseguest who is listed as NOT knowing that fact says it or acts on it as something they know: "
    "the sentence states the fact's meaning, in any wording, as that houseguest's own knowledge. Do not report: a question; a guess, a worry, a suspicion or a hedge (maybe, I wonder, "
    "someone might); a sentence about a different fact that merely shares a topic or a name; the player's own words; a houseguest who is not listed as not knowing that fact; "
    "a sentence that gives only part of the topic without the fact's content; a houseguest's own opinion, impression or general remark about someone, even one that resembles what the fact says (the fact is "
    "something that was said, done or decided, not a view anyone may hold). If unsure, do not report. Report with the tool only; an empty list when there is none.")

TOOL = {"type": "function", "function": {
    "name": TOOL_NAME,
    "description": "The (sentence, fact) pairs where a houseguest voices a fact they do not know (an empty list when none).",
    "parameters": {"type": "object", "properties": {"leaks": {"type": "array", "maxItems": 8, "items": {
        "type": "object", "properties": {"sentence": {"type": "integer", "minimum": 1}, "fact": {"type": "integer", "minimum": 1}},
        "required": ["sentence", "fact"]}}}, "required": ["leaks"]}}}


def _non_holders(fact: dict, names: "list[str]") -> "list[str]":
    """The active houseguests who are NOT among the fact's holders (the wall's own holder test: an exact or contained name)."""
    allowed = set(fact.get("knownTo") or [])
    return [n for n in names if n.lower() not in allowed and not any(n.lower() in a or a in n.lower() for a in allowed)]


def candidates(sents, facts: list, names: "list[str]", stages) -> "tuple[list, list, dict, list]":
    """The sentences worth asking about and the facts to ask with. A sentence qualifies when it stages a houseguest who is a non-holder of some fact and is not a verbatim recital
    (the wall's). Returns (sentences, facts, who, keep): `facts` are the ones sent, numbered 1.. in the call; `keep[j-1]` is the sent fact j's index in the manifest; `who[(sentence no, j)]` is the
    staged non-holders: the ONLY pairs an answer can count for."""
    from routes import chat_helpers as ch
    qual, used = [], {}
    for n, off, s in sents:
        staged = [x for x in names if stages(s, x)]
        if not staged:
            continue
        try:
            if ch._sentence_leaks_sealed(s, facts, names):
                continue  # a recital: the wall's rule has it
        except Exception:  # failsoft-ok: judge it rather than skip it
            pass
        hit = {k: [x for x in staged if x in _non_holders(f, names)] for k, f in enumerate(facts)}
        hit = {k: v for k, v in hit.items() if v}
        if hit:
            qual.append((n, off, s))
            used[n] = hit
    qual = qual[:MAX_SENTENCES]
    keep = sorted({k for n, _o, _s in qual for k in used[n]})[:MAX_FACTS]
    order = {k: j for j, k in enumerate(keep, 1)}
    who = {(n, order[k]): v for n, _o, _s in qual for k, v in used[n].items() if k in order}
    return qual, [facts[k] for k in keep], who, keep


def _messages(sents, facts: list, names: "list[str]") -> "list[dict]":
    fl = "\n".join(f"F{j}: {' '.join(str(f.get('content') or '').split())} (not known to: {', '.join(_non_holders(f, names)) or 'nobody listed'})" for j, f in enumerate(facts, 1))
    body = "\n".join(f"({n}) {' '.join(s.split())}" for n, _o, s in sents)
    return [{"role": "system", "content": PROMPT}, {"role": "user", "content": f"FACTS:\n{fl}\n\nREPLY:\n{body}"}]


async def judge(text: str, facts: list, names: "list[str]", stages, *, owner=None, call=None, endpoint=None) -> "Optional[list[tuple[int, int, str, int]]]":
    """[(sentence number, offset, sentence, manifest fact number 1..)] reported and structurally valid, [] when nothing qualifies, None when it could not judge (fail-open)."""
    sents = [x for x in fj._sentences(text) if x[2].strip()]
    qual, used, who, keep = candidates(sents, facts, names, stages)
    if not qual or not used:
        return []
    ep = endpoint or fj._endpoint(owner)
    if not ep:
        fj._note_error("no-utility-model")
        return None
    ov = fj.OVERRIDE.get()
    if call is None and ov is not None:
        call = ov[1]
    if call is None:
        from src.llm_core import llm_tool_call_async as call
    url, model, headers = ep
    fj._count_turn(owner, "knowledge-judge-turns")
    usage: dict = {}
    t0 = time.monotonic()
    try:
        calls = await asyncio.wait_for(call(url, model, _messages(qual, used, names), [TOOL], tool_choice=TOOL_CHOICE, temperature=0.0, max_tokens=MAX_TOKENS,
                                            headers=headers, timeout=max(fj.timeout_s(), 5.0), usage_out=usage), timeout=fj.timeout_s())
    except asyncio.TimeoutError:
        fj._note_error("timeout")
        fj._count_turn(owner, "knowledge-judge-timeout")
        return None
    except Exception as e:  # failsoft-ok: the other rules decide
        fj._note_error(type(e).__name__)
        fj._count_turn(owner, "knowledge-judge-error")
        return None
    with fj._lock:
        fj._STATS["calls"] += 1
        fj._STATS["ok"] += 1
        fj._STATS["ms"].append((time.monotonic() - t0) * 1000.0)
        fj._STATS["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
        fj._STATS["completion_tokens"] += int(usage.get("completion_tokens") or 0)
    by_no = {n: (off, s) for n, off, s in qual}
    seen, out = set(), []
    for c in calls or []:
        if (c or {}).get("name") != TOOL_NAME:
            continue
        for it in ((c.get("arguments") or {}).get("leaks") or [])[:8]:
            if not isinstance(it, dict):
                continue
            n, k = it.get("sentence"), it.get("fact")
            if isinstance(n, int) and not isinstance(n, bool) and isinstance(k, int) and not isinstance(k, bool) and (n, k) in who and n not in seen:
                seen.add(n)  # the structural check: the pair was asked about AND a staged non-holder is in that sentence
                out.append((n, by_no[n][0], by_no[n][1], keep[k - 1] + 1))   # the manifest's own number, not the sent list's
    return out


async def knowledge_paraphrase_hits(text, snap, ctx):
    if not fj.enabled() or not (text or "").strip():
        return []
    from routes import chat_helpers as ch
    from src.one_check_rules import knowledge as kn
    from src.one_check_rules.scene import live_signature
    try:
        facts = kn._manifest(ctx)
    except kn.ManifestUnreadable:
        return []  # the wall's rule fails closed on this; this one only adds, so it just stands down
    if not facts:
        return []
    live = live_signature(snap) or {}
    names = list(dict.fromkeys([str(n).strip() for n in (live.get("activeNames") or []) if str(n).strip()] + list(ch._kw_active_names(getattr(ctx, "owner", None)) or [])))
    if not names:
        return []
    got = await judge(text, facts, names, ch._stages_in_scene, owner=getattr(ctx, "owner", None))
    if not got:
        return []
    return [one_check.Hit(n, (off, off + len(s)), s.strip() or s, source=("house",)) for n, off, s, _k in got]


def register() -> None:
    one_check.register_rule(RULE, "knowledge", knowledge_paraphrase_hits, mode=one_check.MODE_COUNT)
