"""ORW-1249 (contract step 4, slice S2): the turn-level run of the one check. `check_turn` is called by the agent loop ONCE per game turn, only under `agent_loop.one_check_active`, with the whole
held reply. It runs the check, asks for at most ONE rewrite, runs the SAME check on the rewrite with the SAME snapshot, and says what the player gets. It touches no text and no stream: the caller
applies the verdict. Nothing it logs carries text (rule names and numbers only); nothing of the note or the draft is kept after the call."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable, NamedTuple, Optional

from src import one_check

logger = logging.getLogger(__name__)

REWRITE_TIMEOUT_S = 12.0  # the rewrite call's hard timeout (the slowest prose round in the season logs took 12.6 s)
MAX_FINDINGS = 12  # at most this many findings enter the rewrite note; the rest are counted


class Verdict(NamedTuple):
    result: str  # pass | rewritten | plain | pause
    text: Optional[str]  # the whole reply to show (rewritten / plain); None for pass and pause
    findings: int
    rules: "tuple[str, ...]"
    rewrite: int  # 1 when a rewrite call was made
    check_ms: int
    rewrite_ms: int
    capped: int  # findings beyond MAX_FINDINGS (counted, not sent)


def journal_line(v: Verdict) -> str:
    return "[one-check] findings=%d rules=%s rewrite=%d result=%s check_ms=%d rewrite_ms=%d" % (v.findings, ",".join(v.rules) or "-", v.rewrite, v.result, v.check_ms, v.rewrite_ms)


def _plain(snap_facts: dict) -> Optional[str]:
    facts = {k: snap_facts[k] for k in ("present", "part_of_day") if k in snap_facts}
    facts["outcomes"] = []
    return one_check.plain_line(facts, "game")


async def check_turn(owner: Any, draft: str, *, messages: list, rewrite: "Callable[[list], Awaitable[str]]", tools_called=(), alt_state=None, skip_facts=(), reader=None) -> Verdict:
    """The verdict for the whole held `draft`. `rewrite(messages) -> text` is the caller's model call (no tools, temperature 0, non-streaming; "" when it failed or asked for a tool); it is
    bounded here by REWRITE_TIMEOUT_S. A Stop (cancellation) is never swallowed. pause = the game state could not be read (decision O3) or no plain line can be composed: the caller gives the
    honest pause line, never the draft."""
    from src.one_check_rules import register_all
    register_all()
    ctx = one_check.CheckContext(owner, "game", reader=reader, tools_called=tools_called)
    ctx.alt_state, ctx.skip_facts = alt_state, tuple(skip_facts or ())
    t0 = time.monotonic()
    res = await one_check.run_check(ctx, draft)
    check_ms = int((time.monotonic() - t0) * 1000)
    if res.result == one_check.RESULT_UNREADABLE:
        return Verdict("pause", None, 0, (), 0, check_ms, 0, 0)
    if not res.findings:
        return Verdict("pass", None, 0, (), 0, check_ms, 0, 0)
    found = res.findings[:MAX_FINDINGS]
    rules = tuple(dict.fromkeys(f.rule for f in res.findings))
    snap_facts = one_check.snapshot_facts(await ctx.snapshot(), ctx)
    t1, good = time.monotonic(), None
    try:
        raw = await asyncio.wait_for(rewrite(one_check.rewrite_messages(messages, draft, found, limit=MAX_FINDINGS)), REWRITE_TIMEOUT_S)
        raw = (raw or "").strip()
        from src.tool_parsing import tool_call_opener_index
        if raw and tool_call_opener_index(raw) < 0:  # a rewrite that tries to call a tool is no rewrite
            again = await one_check.run_check(ctx, raw, attempt=1)  # same context: no second state read
            if again.result == one_check.RESULT_PASS and not again.findings:
                good = raw
    except asyncio.CancelledError:
        raise
    except Exception:  # failsoft-ok: a failed rewrite is the plain line, never the draft
        logger.warning("[one-check] rewrite failed")
    rewrite_ms = int((time.monotonic() - t1) * 1000)
    base = (len(res.findings), rules, 1, check_ms, rewrite_ms, len(res.findings) - len(found))
    if good:
        return Verdict("rewritten", good, *base)
    line = _plain(snap_facts)
    return Verdict("plain", line, *base) if line else Verdict("pause", None, *base)
