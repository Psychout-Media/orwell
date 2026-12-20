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
SECOND_REWRITE_BUDGET_S = 30.0  # ORW-1737: the second rewrite starts only while the check and the first rewrite together have used less than this (a rewrite is ~3 s, a check ~1 s)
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
    tail_dropped: int = 0  # 2 when the replacement asks its own question; 1 when the ask_user question did not pass the check with the replacement and was left out


def _note_rule_counts(owner: Any, res) -> None:
    """ORW-1249 dev season: the first check's results by rule, as counters on the turn's ledger row ("one-check-counted:<rule>" for a rule in count mode, "one-check-found:<rule>"
    for a promoted one). Rule names and numbers only. Never raises."""
    try:
        from src.orwell_sync_ledger import note_counter
        by: dict = {}
        for prefix, items in (("one-check-counted:", res.counted), ("one-check-found:", res.findings)):
            for f in items:
                by[prefix + f.rule] = by.get(prefix + f.rule, 0) + 1
        for name, n in by.items():
            note_counter(owner, name, n)
    except Exception:  # failsoft-ok: accounting only
        pass


#: ORW-1270 (TC-0.11): the fact kinds that are closed game facts. A rule of one of these that only counts (it does not hold the reply back) and fires on the text SHOWN is a contradiction the player read.
CLOSED_FACT_KINDS = frozenset({"presence", "outcome", "part-of-day", "clock", "asleep", "bed", "count", "result", "schedule"})


def _note_shown(owner: Any, shown) -> None:
    """ORW-1270: count the checked reply, and whether the text shown still carried a closed-fact contradiction (`shown` is the check result for that text, None for a plain or pause line). Never raises."""
    try:
        from src.orwell_sync_ledger import note_counter
        note_counter(owner, "one-check-ran")
        if shown is not None and any(f.fact_kind in CLOSED_FACT_KINDS for f in shown.counted):
            note_counter(owner, "contradiction-shown")
    except Exception:  # failsoft-ok: accounting only
        pass


def _note_plain_line(owner: Any) -> None:
    """ORW-1272 (TC-0.13): the reply was given up for the plain engine line: a fallback turn, and out of sync. Never raises."""
    try:
        from src.orwell_sync_ledger import note_counter
        note_counter(owner, "fallback-line:one-check")
    except Exception:  # failsoft-ok: accounting only
        pass


def journal_line(v: Verdict) -> str:
    return "[one-check] findings=%d rules=%s rewrite=%d result=%s check_ms=%d rewrite_ms=%d" % (v.findings, ",".join(v.rules) or "-", v.rewrite, v.result, v.check_ms, v.rewrite_ms)


import json
import re

# The public outcome of a committed tool call, from a FIXED table: the tool name and (for a move) the room argument, nothing else of the call. Any other tool says nothing here.
_ROOM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,39}$")
_OUTCOMES = {"turnIn": "You turned in for the night.", "claimBed": "You took a bed."}


def tool_outcomes(tool_events) -> "list[str]":
    """Plain public outcomes of this turn's COMMITTED tool calls (exit code 0 or none), whitelisted fields only (the tool name; a move's room). Never the call's output or other arguments."""
    out = []
    for ev in tool_events or ():
        if not isinstance(ev, dict) or ev.get("exit_code") not in (None, 0):
            continue
        name = ev.get("tool")
        if name in _OUTCOMES:
            out.append(_OUTCOMES[name])
        elif name == "moveTo":
            try:
                args = json.loads(ev.get("command") or "{}")
            except Exception:  # failsoft-ok: no room named, no clause
                args = {}
            room = args.get("room") if isinstance(args, dict) else None
            if isinstance(room, str) and _ROOM_RE.match(room.strip()):
                out.append(f"You went to the {room.strip().replace('-', ' ')}.")
    return list(dict.fromkeys(out))[:6]


_CONTENT_FREE_MARK = "leave it out"  # the closing words of one_check._content_free: a correction that names no fact for the rewrite to use


def _capture_findings(res, snap_raw, snap_facts, attempt: int = 0) -> None:
    """ORW-1737: kit-only (setting `game_one_check_capture`, off by default): one line per checked reply with findings, in `one-check-capture.jsonl` in the data dir, so a rejected rewrite can be read
    offline: each finding's rule, sentence and correction, the room and who was present. Never raises; never changes the reply."""
    try:
        import json
        import os
        if os.environ.get("ORWELL_KIT_RUN") != "1":  # the capture writes the reply's own text to disk: a kit run only (the kit's stage script sets this in the process env), never a prod install, whatever the saved setting says
            return
        from src import settings as _st
        if not _st.get_setting("game_one_check_capture", False):
            return
        from src import llm_trace
        wh = snap_raw.get("whereabouts") if isinstance(snap_raw, dict) and isinstance(snap_raw.get("whereabouts"), dict) else {}
        row = {"ts": int(time.time() * 1000), "attempt": attempt, "room": wh.get("room"), "present": list(snap_facts.get("present") or []), "part_of_day": snap_facts.get("part_of_day"),
               "findings": [{"rule": f.rule, "sentence_no": f.sentence_no, "sentence": f.sentence, "correction": f.correction} for f in res.findings]}
        with open(os.path.join(llm_trace._data_dir(), "one-check-capture.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    except Exception:  # failsoft-ok: a capture never changes the reply
        pass


def content_free_by_rule(found) -> dict:
    """ORW-1737: how many of each rule's findings reached the rewrite with a content-free correction (nothing to fix it with). Counts and rule names only."""
    out: dict = {}
    for f in found or ():
        if _CONTENT_FREE_MARK in str(getattr(f, "correction", "") or ""):
            out[f.rule] = out.get(f.rule, 0) + 1
    return out


def _plain(snap_facts: dict, outcomes=()) -> Optional[str]:
    facts = {k: snap_facts[k] for k in ("present", "part_of_day") if k in snap_facts}
    facts["outcomes"] = list(outcomes)
    try:  # ORW-1731/1737: why a plain line is as short as it is - key names and counts only, never a name or any text
        _pr = snap_facts.get("present")
        logger.info("[one-check-diag] plain line facts: snapshot-keys=%s present=%s outcomes=%d", ",".join(sorted(str(k) for k in snap_facts)) or "-", ("absent" if "present" not in snap_facts else str(len(_pr)) if isinstance(_pr, (list, tuple)) else "unusable"), len(facts["outcomes"]))
    except Exception:  # failsoft-ok: a diagnostic line never changes the reply
        pass
    return one_check.plain_line(facts, "game")


PRIOR_REPLIES = 6  # ORW-1765: how many of the narrator's earlier replies an exact repeat is looked for in


def prior_replies(messages) -> "tuple[str, ...]":
    """ORW-1765: the text of the last PRIOR_REPLIES assistant messages of the conversation (plain strings only; a tool turn has no text here). Never raises."""
    try:
        out = [m.get("content") for m in (messages or ()) if isinstance(m, dict) and m.get("role") == "assistant" and isinstance(m.get("content"), str) and m.get("content").strip()]
        return tuple(out[-PRIOR_REPLIES:])
    except Exception:  # failsoft-ok: no history, no repeat finding
        return ()


def season_reply_digests(rows) -> "frozenset[str]":
    """ORW-1765: the digests of EVERY narrator reply in the season's saved rows (`sess.get_context_messages(current_season_only=True)` dicts), not the prompt's trimmed window: a model that
    cycles a few reply shapes brings one back many replies later. Digests only (a 40-char floor, as the rule), no text kept. Derived from the stored rows each turn, so a restart or a reload
    needs no second store. Never raises."""
    try:
        from src.one_check_rules.repeat_reply import reply_digest
        out = {reply_digest(m.get("content")) for m in (rows or ()) if isinstance(m, dict) and m.get("role") == "assistant" and isinstance(m.get("content"), str)}
        out.discard(None)
        return frozenset(out)
    except Exception:  # failsoft-ok: no history, no repeat finding
        return frozenset()


def session_reply_digests(sess) -> "frozenset[str]":
    """ORW-1765: `season_reply_digests` over a live chat session's rows in the narrator's own scope (current season; no casting turn, no slash chatter, nothing before the live boundary), read off the
    rows themselves so a late-season save costs about one attribute read per row, not a rebuild of the whole prompt list. Each row remembers its own digest (keyed by the exact content it was made
    from), so a reload (fresh row objects), a delete or a regenerate (the rows are the truth) and an edit (new content) all stay right with no second store. Never raises."""
    try:
        from src.one_check_rules.repeat_reply import reply_digest
        from core.models import current_season_rows
        rows = current_season_rows(getattr(sess, "history", None))
        boundary = next((i for i, m in enumerate(rows) if (m.metadata or {}).get("phase") == "game"), -1)
        out = set()
        for i, m in enumerate(rows):
            if m.role != "assistant" or not isinstance(m.content, str):
                continue
            md = m.metadata or {}
            if md.get("source") == "slash" or md.get("phase") == "casting" or (boundary >= 0 and i < boundary and md.get("phase") != "game"):
                continue
            memo = getattr(m, "_reply_digest", None)
            if memo is None or memo[0] != m.content:
                memo = (m.content, reply_digest(m.content))
                try:
                    m._reply_digest = memo
                except Exception:  # failsoft-ok: no memo, just recomputed next turn
                    pass
            if memo[1] is not None:
                out.add(memo[1])
        return frozenset(out)
    except Exception:  # failsoft-ok: no history, no repeat finding
        return frozenset()


async def check_turn(owner: Any, draft: str, **kw) -> Verdict:
    """`_check_turn`, then ORW-1313: the turn's held draft assurances are settled on the verdict (written on a pass, dropped otherwise; dropped when the check itself fails)."""
    from src import shown_promise_gate as _spg
    try:
        v = await _check_turn(owner, draft, **kw)
    except BaseException:
        await _spg.settle(owner, "error")
        raise
    await _spg.settle(owner, v.result)
    return v


async def _check_turn(owner: Any, draft: str, *, messages: list, rewrite: "Callable[[list], Awaitable[str]]", tool_events=(), alt_state=None, skip_facts=(), reader=None, commit=None, tail="", player_msg="", prior=None, digests=None) -> Verdict:
    """The verdict for the whole held `draft`. `rewrite(messages) -> text` is the caller's model call (no tools, temperature 0, non-streaming; "" when it failed or asked for a tool); it is
    bounded here by REWRITE_TIMEOUT_S. The caller's `rewrite` also runs the text through the still-deleting per-chunk rules. `commit(relevant)` (ORW-1156, decision L2) is awaited BEFORE the
    check when the draft claims a bed or a room: the engine runs the player's own request, and the state is read after it (the claim facts are never findings). A Stop (cancellation) is never swallowed. pause = the game state could not be read (decision O3) or no plain line can be composed: the caller gives the
    honest pause line, never the draft."""
    from src.one_check_rules import register_all
    register_all()
    tools_called = [ev.get("tool") for ev in tool_events or () if isinstance(ev, dict)]

    def new_ctx():
        c = one_check.CheckContext(owner, "game", reader=reader, tools_called=tools_called)
        c.alt_state, c.skip_facts = alt_state, tuple(skip_facts or ())
        c.prior_replies = tuple(prior) if prior is not None else prior_replies(messages)  # ORW-1765: the narrator's last replies in this conversation (the caller passes the ones from before this turn's own rounds), for the exact-repeat rule
        c.prior_digests = frozenset(digests) if digests else frozenset()  # ORW-1765: digests of every narrator reply this season (the prompt's history is trimmed; the saved rows are not)
        c.player_msg = str(player_msg or "")  # ORW-1249 S11: the player's own message, for the player-voice rule
        return c
    ctx = new_ctx()
    t0 = time.monotonic()
    if commit is not None:
        snap0 = await ctx.snapshot()
        if snap0 is not None:
            from src.one_check_rules.predisplay import COMMIT_FACTS, scan_facts
            rel = [(c, sent) for _n, _o, sent, c in scan_facts(draft, snap0, owner, ctx.skip_facts) if c.fact in COMMIT_FACTS]
            if rel and await commit(rel):
                ctx = new_ctx()  # the engine's own writes changed the board: ONE fresh read, then the same context serves both checks
    outs = tool_outcomes(tool_events)  # AFTER the claim commit: a bed or room the player just took is in the plain line
    ctx.tool_outcomes = tuple(outs)
    res = await one_check.run_check(ctx, draft)
    check_ms = int((time.monotonic() - t0) * 1000)
    _note_rule_counts(owner, res)
    if res.result == one_check.RESULT_UNREADABLE:
        return Verdict("pause", None, 0, (), 0, check_ms, 0, 0)
    if not res.findings and one_check.fail_closed_error(res):  # ORW-1249 S10: a promoted fail-closed rule could not judge: the draft is not shown
        line = _plain(one_check.snapshot_facts(await ctx.snapshot(), ctx), tool_outcomes(tool_events))
        rules = tuple(r for r in res.errors if r in one_check.FAIL_CLOSED_RULES)
        _note_shown(owner, None)
        if line:
            _note_plain_line(owner)
        return Verdict("plain", line, 0, rules, 0, check_ms, 0, 0) if line else Verdict("pause", None, 0, rules, 0, check_ms, 0, 0)
    if not res.findings:
        _note_shown(owner, res)
        return Verdict("pass", None, 0, (), 0, check_ms, 0, 0)
    found = res.findings[:MAX_FINDINGS]
    rules = tuple(dict.fromkeys(f.rule for f in res.findings))
    snap_raw = await ctx.snapshot()
    snap_facts = one_check.snapshot_facts(snap_raw, ctx)
    _capture_findings(res, snap_raw, snap_facts)
    t1, good, good_check = time.monotonic(), None, None
    try:
        logger.info("[one-check-diag] rewrite asked: findings=%d content-free=%s", len(found), ",".join(f"{k}:{v}" for k, v in sorted(content_free_by_rule(found).items())) or "-")  # ORW-1737: counts only
    except Exception:  # failsoft-ok: a diagnostic line never changes the reply
        pass
    why = "exception"  # ORW-1737: why a rewrite was not taken, counts and rule names only (never any text)
    cur_draft, cur_found = draft, found
    try:
        from src.tool_parsing import tool_call_opener_index
        for attempt_no in (1, 2):  # ORW-1737 (TC-4.2 amended 2026-12-20): a rejected rewrite gets ONE more rewrite, of the first rewrite, before the plain line
            budget = REWRITE_TIMEOUT_S
            if attempt_no == 2:
                left = SECOND_REWRITE_BUDGET_S - (time.monotonic() - t0)
                if left <= 0:  # out of the turn's time: the plain line goes out as it did before
                    why += ":no-time-for-second"
                    break
                budget = min(REWRITE_TIMEOUT_S, left)
            raw = await asyncio.wait_for(rewrite(one_check.rewrite_messages(messages, cur_draft, cur_found, limit=MAX_FINDINGS)), budget)
            raw = (raw or "").strip()
            why = "empty" if not raw else "tool-call"
            if not raw or tool_call_opener_index(raw) >= 0:  # a rewrite that tries to call a tool is no rewrite
                break
            again = await one_check.run_check(ctx, raw, attempt=1)  # same context: no second state read
            if again.findings:
                _capture_findings(again, snap_raw, snap_facts, attempt_no)  # ORW-1737 (kit only): what the re-check found in the rewrite
            if again.result == one_check.RESULT_PASS and not again.findings and not one_check.fail_closed_error(again):
                good, good_check = raw, again
                break
            if one_check.fail_closed_error(again):
                why = "recheck-error"
                break
            why = "recheck-findings:" + (",".join(dict.fromkeys(f.rule for f in again.findings)) or "-")
            if not again.findings:
                break
            cur_draft, cur_found = raw, again.findings[:MAX_FINDINGS]  # the second rewrite corrects the FIRST rewrite by the re-check's own findings
    except asyncio.CancelledError:
        raise
    except Exception:  # failsoft-ok: a failed rewrite is the plain line, never the draft
        logger.warning("[one-check] rewrite failed")
    if not good:
        try:
            logger.info("[one-check-diag] rewrite not taken: why=%s", why)
        except Exception:  # failsoft-ok: a diagnostic line never changes the reply
            pass
    rewrite_ms = int((time.monotonic() - t1) * 1000)
    base = (len(res.findings), rules, 1, check_ms, rewrite_ms, len(res.findings) - len(found))
    async def with_tail(text):
        """The ask_user question is shown with the reply, so it is checked with it: kept only when the replacement does not already ask something and the whole passes the same check."""
        t = (tail or "").strip()
        if not t or t in text:
            return text, 0
        if "?" in text:
            return text, 2  # the replacement asks its own question: the ask_user one is left out (counted apart from a question that failed the check)
        cand = (text + "\n\n" + t).strip()
        again = await one_check.run_check(ctx, cand, attempt=1)
        return (cand, 0) if again.result == one_check.RESULT_PASS and not again.findings and not one_check.fail_closed_error(again) else (text, 1)
    if good:
        text, dropped = await with_tail(good)
        _note_shown(owner, good_check)
        return Verdict("rewritten", text, *base, dropped)
    if all(one_check.rule_mode(f.rule) == one_check.MODE_ONCE for f in res.findings):
        # ORW-1285 (S10): only omissions (a must-voice item left out), and the one rewrite failed or still missed: the draft stands (nothing in it is wrong; a missed departure is re-grounded next turn by the exit check)
        _note_shown(owner, res)
        return Verdict("pass", None, *base)
    line = _plain(snap_facts, outs)
    if not line:
        return Verdict("pause", None, *base)
    text, dropped = await with_tail(line)
    _note_shown(owner, None)
    _note_plain_line(owner)
    return Verdict("plain", text, *base, dropped)
