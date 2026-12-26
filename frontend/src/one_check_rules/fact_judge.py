"""ORW-1249 C.2: the fact judge. One rule of the one check that asks the utility model, at temperature 0 with its tool choice forced,
which numbered sentences of the narrator's reply state as fact something the turn's fact sheet contradicts.

Why: rules alone miss fresh phrasing (two blind sets agree, ORW-1382). The judge reads the reply against the facts instead.

What it may do: report a sentence number and a key from a fixed list. Nothing else of its answer is used. A finding goes into the
check's existing single rewrite, and the correction there is built by the frame from the snapshot (`one_check.build_correction`),
never from the judge's words. It never cuts text.

Fail-open: off, no utility model, a timeout, an error or an unusable answer all return no hits, so the other rules decide as before.
Failures are counted by class. Nothing of the reply or the fact sheet is logged.

The sheet is built from the check's one snapshot (no new read) and holds only the public closed-set board the House Status gadget
shows, plus a THIS TURN line: what moved on the board since the turn started (from the turn's starting beat signature) and the turn's
tool outcomes. On a quiet turn (nothing moved, no outcome) it says "not known", exactly the sheet the passing C.2 run sent: saying
"nothing changed" failed the precision bar (ORW-1525).

Latency: the reply is split into its paragraphs and each batch is judged in its own call, all at once, so the check waits on the
slowest short call, not one long one (`MAX_CALLS`). The agent loop may start a paragraph's call while the rest of the reply is still
being written (`prejudge`); the check then reuses that answer. The critical-path wait is `game_one_check_judge_timeout_s`.

Settings (read per turn): `game_one_check_judge` (on), `game_one_check_judge_timeout_s` (2.0),
`game_one_check_judge_max_rewrite_rate` (0.05: the share of turns on which the judge may ask for a rewrite; past it, over the last
`RATE_WINDOW` turns, its findings are counted instead of acted on, an open question for Ryne on ORW-1249).
"""
from __future__ import annotations

import asyncio
import contextvars
import hashlib
import logging
import threading
import time
from collections import deque
from typing import Any, Awaitable, Callable, Optional

from src import one_check

logger = logging.getLogger(__name__)

RULE = "fact-judge"
TOOL_NAME = "reportContradictions"
TOOL_CHOICE = {"type": "function", "function": {"name": TOOL_NAME}}
KEYS = ("hoh", "nominees", "veto-holder", "veto-used", "evicted", "in-house", "player-status", "moved-this-turn", "vote")
# The judge's key -> the frame's whitelisted outcome key (the correction's value); "" = every outcome key the snapshot has.
FRAME_KEY = {"promise": "no_promise", "hoh": "hoh", "nominees": "nominees", "veto-used": "veto_decision", "evicted": "evicted"}
MAX_CALLS = 3
MAX_TOKENS = 200
RATE_WINDOW = 100
DEFAULT_TIMEOUT_S = 2.0
DEFAULT_MAX_REWRITE_RATE = 0.05

PROMPT = (
    "You check a narrator's reply in a Big Brother game against the game's facts. You are given FACTS and the reply's numbered "
    "sentences. Report a sentence only when the NARRATOR states as plain fact something the FACTS contradict: the wrong Head of "
    "Household, the wrong nominees, the wrong veto holder or veto use, someone evicted who is not, someone in the house who was "
    "evicted, a result that happened this turn when FACTS say nothing moved, or a wrong vote. Do not report: words inside quotation "
    "marks (houseguests may lie or guess); a hedge, wish, plan, guess, question or conditional; a negation that is true; anything "
    "the FACTS do not cover. If unsure, do not report. Report with the tool only; an empty list when nothing is contradicted.")

TOOL = {"type": "function", "function": {
    "name": TOOL_NAME,
    "description": "The sentences the FACTS contradict (an empty list when none).",
    "parameters": {"type": "object", "properties": {"contradictions": {"type": "array", "maxItems": 12, "items": {
        "type": "object", "properties": {"sentence": {"type": "integer", "minimum": 1}, "key": {"type": "string", "enum": list(KEYS)}},
        "required": ["sentence", "key"]}}}, "required": ["contradictions"]}}}

# ORW-737: sent ONLY when the sheet carries a NO PROMISE line, so every other turn's call stays byte for byte the measured one.
PROMISE_LINE = "NO PROMISE GIVEN: "
PROMISE_PROMPT = (
    " One more kind, key \"promise\", and for it words inside quotation marks DO count: the NO PROMISE GIVEN line names houseguests who have "
    "not promised the player something. Report a sentence in which one of them gives exactly that promise, in speech or by a handshake or "
    "nod the narrator describes as sealing it. A promise is any vow of what they will do or will never do for the player, however it is put: "
    "a flat \"never\" or \"I would never\" about the act, or a plain statement of what they would do if they hold the power (\"I win it, I use it "
    "on you\") said as a pledge to the player, counts. Do not report a refusal, a dodge, a hedge (maybe, we'll see), an open condition, a question, "
    "the player's own words, or another houseguest's.")
PROMISE_TOOL = {"type": "function", "function": {
    "name": TOOL_NAME,
    "description": TOOL["function"]["description"],
    "parameters": {"type": "object", "properties": {"contradictions": {"type": "array", "maxItems": 12, "items": {
        "type": "object", "properties": {"sentence": {"type": "integer", "minimum": 1}, "key": {"type": "string", "enum": [*KEYS, "promise"]}},
        "required": ["sentence", "key"]}}}, "required": ["contradictions"]}}}

_lock = threading.Lock()
_STATS = {"calls": 0, "ok": 0, "errors": {}, "ms": deque(maxlen=500), "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0, "cost_unknown": 0}
_TURNS: "deque[bool]" = deque(maxlen=RATE_WINDOW)  # per judged turn: did the judge find anything
_PRE: "dict[str, asyncio.Future]" = {}  # prejudge: (owner, sheet, batch) digest -> the call's future
_PRE_MAX = 64
# The measurement's override, per task (live turns never see it): (endpoint, call). Set => the judge runs whatever the setting says.
OVERRIDE: "contextvars.ContextVar[Optional[tuple]]" = contextvars.ContextVar("fact_judge_override", default=None)
# ORW-1249 / ORW-1531: True in a measurement or probe task: its rows are not player turns, so they neither enter the rewrite-rate window nor are held back by it.
UNMETERED: "contextvars.ContextVar[bool]" = contextvars.ContextVar("fact_judge_unmetered", default=False)


def _setting(name: str, default):
    try:
        from src.settings import get_setting
        v = get_setting(name, default)
        return default if v is None else v
    except Exception:  # failsoft-ok: no settings store, the defaults stand
        return default


def enabled() -> bool:
    return OVERRIDE.get() is not None or bool(_setting("game_one_check_judge", True))


def timeout_s() -> float:
    try:
        return max(0.2, float(_setting("game_one_check_judge_timeout_s", DEFAULT_TIMEOUT_S)))
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT_S


def max_rewrite_rate() -> float:
    try:
        return min(1.0, max(0.0, float(_setting("game_one_check_judge_max_rewrite_rate", DEFAULT_MAX_REWRITE_RATE))))
    except (TypeError, ValueError):
        return DEFAULT_MAX_REWRITE_RATE


# -- the fact sheet ----------------------------------------------------------------------------------------------------------------

def _name(n) -> Optional[str]:
    v = n.get("name") if isinstance(n, dict) else None
    return str(v).strip() if isinstance(v, str) and v.strip() else None


def _names(ns) -> "list[str]":
    return [x for x in (_name(n) for n in (ns if isinstance(ns, list) else [])) if x]


def moved(before: Optional[dict], live: Optional[dict]) -> Optional["list[str]"]:
    """What moved on the board between the turn's starting signature and the live one; None when the start is unknown."""
    if not isinstance(before, dict) or not isinstance(live, dict):
        return None
    out = []
    if before.get("hohName") != live.get("hohName") and live.get("hohName"):
        out.append(f"{live['hohName']} became Head of Household")
    if sorted(before.get("nomNames") or []) != sorted(live.get("nomNames") or []) and live.get("nomNames"):
        out.append("the nominees became " + ", ".join(live["nomNames"]))
    if before.get("vetoHolderName") != live.get("vetoHolderName") and live.get("vetoHolderName"):
        out.append(f"{live['vetoHolderName']} won the veto")
    gone = sorted(set(live.get("evictedNames") or []) - set(before.get("evictedNames") or []))
    if gone:
        out.append(", ".join(gone) + " left the house")
    if before.get("phase") != live.get("phase") and live.get("phase"):
        out.append(f"the phase moved to {live['phase']}")
    return out


def fact_sheet(snap: dict, *, before: Optional[dict] = None, live: Optional[dict] = None, outcomes=()) -> str:
    """The judge's facts: the public board from the snapshot, plus THIS TURN. Names and closed-set values only (no hidden field)."""
    s = snap if isinstance(snap, dict) else {}
    cer = s.get("ceremony") if isinstance(s.get("ceremony"), dict) else {}
    veto = cer.get("veto") if isinstance(cer.get("veto"), dict) else {}
    dec = veto.get("decision") if isinstance(veto.get("decision"), dict) else {}
    house = [h for h in (s.get("house") or []) if isinstance(h, dict)]
    inside = [_name(h) for h in house if (h.get("status") or "active") == "active" and _name(h)]
    player = s.get("player") if isinstance(s.get("player"), dict) else {}
    if inside and _name(player) and (player.get("status") or "active") == "active" and _name(player) not in inside:
        inside.append(_name(player))  # ORW-1531: the engine's `house` holds the houseguests only; the player is in the house too, so "sixteen of you" is the true count, not a contradiction
    out_ = [(_name(h), h.get("status")) for h in house if (h.get("status") or "active") != "active" and _name(h)]
    lines = [(f"WEEK {s['week']} · " if s.get("week") else "") + f"PHASE {s.get('phase') or 'unknown'}"]
    lines.append("HEAD OF HOUSEHOLD: " + (_name(cer.get("hoh")) or "none yet"))
    lines.append("NOMINEES: " + (", ".join(_names(cer.get("nominees"))) or "none yet"))
    holder = _name(veto.get("holder"))
    used = dec.get("used") if dec.get("made") is True else veto.get("used")
    vl = "VETO: " + (f"held by {holder}" if holder else "not won yet")
    if used is True:
        vl += " · used" + (f" on {_name(dec.get('saved'))}" if _name(dec.get("saved")) else "")
    elif used is False:
        vl += " · not used"
    lines.append(vl)
    lines.append("OUT OF THE HOUSE: " + (", ".join(f"{n} ({st})" for n, st in out_) or "nobody yet"))
    lines.append(f"IN THE HOUSE ({len(inside)}): " + ", ".join(inside) if inside else "IN THE HOUSE: unknown")  # ORW-1737: the head count the narrator is given
    comp = cer.get("competition") if isinstance(cer.get("competition"), dict) else {}
    c_in, c_out = _names(comp.get("stillIn")), _names(comp.get("out"))
    if c_in or c_out:  # ORW-1737: a staged competition's drops are the engine's own beats; the narrator is told them, so a narrated drop is not 'a result not announced'
        lines.append("COMPETITION UNDER WAY: still in: " + (", ".join(c_in) or "nobody") + "; out so far: " + (", ".join(c_out) or "nobody"))
    pod = s.get("timeOfDay")
    if isinstance(pod, str) and pod.strip():
        lines.append("PART OF THE DAY: " + pod.strip())
    if _name(player):
        lines.append(f"THE PLAYER: {_name(player)}, {player.get('status') or 'active'}")
    ev = s.get("eviction") if isinstance(s.get("eviction"), dict) else {}
    lv = s.get("lastVote") if isinstance(s.get("lastVote"), dict) else {}  # the measurement's boards; the app reads `eviction`
    if _name(ev.get("evictee")):
        votes = [_name(v.get("votedFor")) for v in (ev.get("votesRevealed") or []) if isinstance(v, dict)]
        tally = ", ".join(f"{votes.count(n)} to evict {n}" for n in dict.fromkeys(v for v in votes if v))
        lines.append(f"THIS EVICTION: {_name(ev['evictee'])} evicted" + (f" ({tally})" if tally else ""))
    elif lv.get("evicted"):
        lines.append(f"LAST VOTE: {lv['evicted']} evicted" + (f", {lv['tally']}" if lv.get("tally") else ""))
    owed = one_check.unpromised_lines(s)
    if owed:  # ORW-737: the player's own name for "you"
        lines.append(PROMISE_LINE + "; ".join(x.replace(" you off", " the player off").replace(" on you", " on the player") for x in owed))
    mv = moved(before, live)
    told = [str(o) for o in outcomes if str(o).strip()]
    if not mv and not told:  # ORW-1525: a quiet turn reads like an unknown start (the measured, passing sheet)
        lines.append("THIS TURN: not known")
    else:
        lines.append("THIS TURN: " + "; ".join((mv or []) + told))
    return "\n".join(lines)


# -- the call ----------------------------------------------------------------------------------------------------------------------

def _sentences(text: str) -> "list[tuple[int, int, str]]":
    from src.one_check_rules.outcome import _sentences as split
    return split(text)


def paragraphs(sents: "list[tuple[int, int, str]]", text: str) -> "list[list[tuple[int, int, str]]]":
    """The sentences grouped by paragraph (a blank line before the sentence starts a new one), in order."""
    paras: "list[list]" = [[]]
    for i, off, s in sents:
        lead = text[off:off + len(s)][: len(s) - len(s.lstrip())]
        if paras[-1] and ("\n\n" in lead or "\n\n" in text[max(0, off - 2):off]):
            paras.append([])
        paras[-1].append((i, off, s))
    return [p for p in paras if p]


def batches(paras: "list[list[tuple[int, int, str]]]", n: int = MAX_CALLS) -> "list[list[tuple[int, int, str]]]":
    """Paragraphs merged, neighbour with neighbour, into at most `n` batches of similar size, in order."""
    paras = [list(p) for p in paras]
    while len(paras) > n:
        k = min(range(len(paras) - 1), key=lambda j: len(paras[j]) + len(paras[j + 1]))
        paras[k:k + 2] = [paras[k] + paras[k + 1]]
    return paras


def _asks_promise(sheet: str) -> bool:
    return "\n" + PROMISE_LINE in sheet


def _messages(sheet: str, batch) -> "list[dict]":
    body = "\n".join(f"({i}) {' '.join(s.split())}" for i, _o, s in batch)
    return [{"role": "system", "content": PROMPT + (PROMISE_PROMPT if _asks_promise(sheet) else "")}, {"role": "user", "content": f"FACTS:\n{sheet}\n\nREPLY:\n{body}"}]


def _cost(model: str, usage: dict) -> Optional[float]:
    c = usage.get("cost")
    if isinstance(c, (int, float)) and not isinstance(c, bool):
        return float(c)
    try:
        from src.llm_core import _deepseek_cost_estimate
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or usage.get("prompt_cache_hit_tokens") or 0
        return _deepseek_cost_estimate(model, usage.get("prompt_tokens") or 0, cached, usage.get("completion_tokens") or 0)
    except Exception:  # failsoft-ok: an unpriced call counts as cost unknown
        return None


def _count_turn(owner, name: str) -> None:
    """The judge's turns, timeouts and errors on the turn's ledger row, so they outlive the process (the playtest readout). Counts only; never raises."""
    if OVERRIDE.get() is not None:  # a measurement run is not play
        return
    try:
        from src.orwell_sync_ledger import note_counter
        note_counter(owner, name)
    except Exception:  # failsoft-ok: accounting only
        pass


def _note_error(kind: str) -> None:
    with _lock:
        _STATS["errors"][kind] = _STATS["errors"].get(kind, 0) + 1


async def _call_batch(sheet: str, batch, *, call, endpoint) -> "list[tuple[int, str]]":
    """One judge call over one batch: [(sentence number, key)] inside the batch. Raises on failure (the caller fails open)."""
    url, model, headers = endpoint
    usage: dict = {}
    t0 = time.monotonic()
    with _lock:
        _STATS["calls"] += 1
    asks = _asks_promise(sheet)
    calls = await call(url, model, _messages(sheet, batch), [PROMISE_TOOL if asks else TOOL], tool_choice=TOOL_CHOICE, temperature=0.0, max_tokens=MAX_TOKENS,
                       headers=headers, timeout=max(timeout_s(), 5.0), usage_out=usage)
    ms = (time.monotonic() - t0) * 1000.0
    cost = _cost(model, usage)
    with _lock:
        _STATS["ok"] += 1
        _STATS["ms"].append(ms)
        _STATS["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
        _STATS["completion_tokens"] += int(usage.get("completion_tokens") or 0)
        if cost is None:
            _STATS["cost_unknown"] += 1
        else:
            _STATS["cost_usd"] += cost
    nums = {i for i, _o, _s in batch}
    out = []
    for c in calls or []:
        if (c or {}).get("name") != TOOL_NAME:
            continue
        for it in ((c.get("arguments") or {}).get("contradictions") or [])[:12]:
            if not isinstance(it, dict):
                continue
            n, k = it.get("sentence"), it.get("key")
            if isinstance(n, int) and not isinstance(n, bool) and n in nums and (k in KEYS or (asks and k == "promise")):
                out.append((n, k))
    return out


def _endpoint(owner):
    ov = OVERRIDE.get()
    if ov is not None:
        return ov[0]
    from src.endpoint_resolver import resolve_endpoint
    url, model, headers = resolve_endpoint("utility", owner=owner)
    return (url, model, headers) if url and model else None


def _digest(owner, sheet: str, batch) -> str:
    """The key of one paragraph's call: the owner, the sheet and the paragraph's sentences (whitespace-normalised), never their numbers."""
    h = hashlib.sha1()
    for part in (str(owner), sheet, *(s for _i, _o, s in batch)):
        h.update(" ".join(str(part).split()).encode("utf-8", "replace") + b"\x00")
    return h.hexdigest()


def prejudge(owner, sheet: str, paragraph: str, *, call=None, endpoint=None) -> bool:
    """Start the judge on one finished paragraph while the reply is still being written. The check reuses the answer when the same
    paragraph comes back under the same sheet; otherwise the call is simply not used. Never raises; off => nothing. True when started."""
    try:
        if not enabled():
            return False
        sents = [(k, off, s) for k, (_i, off, s) in enumerate([x for x in _sentences(paragraph) if x[2].strip()], 1)]
        if not sents:
            return False
        ep = endpoint or _endpoint(owner)
        if not ep:
            return False
        key = _digest(owner, sheet, sents)
        if key in _PRE:
            return False
        if len(_PRE) >= _PRE_MAX:
            old = _PRE.pop(next(iter(_PRE)))
            old.cancel()
        if call is None:
            ov = OVERRIDE.get()
            call = ov[1] if ov is not None else None
        if call is None:
            from src.llm_core import llm_tool_call_async as call
        _PRE[key] = asyncio.ensure_future(_call_batch(sheet, sents, call=call, endpoint=ep))
        return True
    except Exception:  # failsoft-ok: a prejudge is only a head start
        _note_error("prejudge")
        return False


def cached_sheet(owner) -> Optional[str]:
    """The sheet the check will build, from the read cache only (no fetch) and with no tool outcome: None when the cache is cold. If a
    tool outcome or a newer state changes the check's sheet, the head start simply goes unused."""
    try:
        from routes import chat_helpers as ch
        from src import engine_read_cache, one_check as oc
        from src.predisplay_check import _STATE_FIELDS
        from src.one_check_rules.scene import live_signature
        fields = tuple(dict.fromkeys(tuple(_STATE_FIELDS) + oc._SNAPSHOT_FIELDS))
        snap = engine_read_cache.peek("getGameState", owner, fields=fields)
        if not isinstance(snap, dict):
            return None
        return fact_sheet(snap, before=ch._LAST_BEAT_SIG.get(ch._desync_key(owner)), live=live_signature(snap))
    except Exception:  # failsoft-ok: no head start
        return None


class Prejudger:
    """Per held reply: send each paragraph as it is finished, at most MAX_CALLS - 1 per turn (the last paragraph waits for the check)."""

    def __init__(self, owner):
        self.owner, self.done, self.sent, self.sheet = owner, 0, 0, None

    def feed(self, text: str) -> None:
        if self.sent >= MAX_CALLS - 1 or not _setting("game_one_check", False):
            return
        end = text.rfind("\n\n")
        if end <= self.done:
            return
        para, self.done = text[self.done:end], end
        if not para.strip() or not enabled():
            return
        if self.sheet is None:
            self.sheet = cached_sheet(self.owner) or ""
        if self.sheet and prejudge(self.owner, self.sheet, para):
            self.sent += 1


async def judge(text: str, sheet: str, *, owner=None, call=None, endpoint=None) -> "Optional[list[tuple[int, int, str, str]]]":
    """[(sentence number, offset, sentence, key)] the judge reports, or None when it could not judge (fail-open)."""
    sents = [x for x in _sentences(text) if x[2].strip()]
    if not sents:
        return []
    ep = endpoint or _endpoint(owner)
    if not ep:
        _note_error("no-utility-model")
        return None
    ov = OVERRIDE.get()
    if call is None and ov is not None:
        call = ov[1]
    if call is None:
        from src.llm_core import llm_tool_call_async as call
    _count_turn(owner, "fact-judge-turns")
    paras = paragraphs(sents, text)
    started, rest = [], []
    for p in paras:  # a paragraph the agent loop already sent (prejudge) reuses that call; the rest are batched
        fut = _PRE.pop(_digest(owner, sheet, p), None)
        (started if fut is not None else rest).append((p, fut))

    async def reuse(p, fut):
        local = await fut  # numbered from 1 inside the paragraph: map back
        return [(p[n - 1][0], k) for n, k in local if 1 <= n <= len(p)]

    jobs = [reuse(p, f) for p, f in started]
    jobs += [_call_batch(sheet, b, call=call, endpoint=ep) for b in batches([p for p, _f in rest], max(1, MAX_CALLS - len(started)))]
    try:
        res = await asyncio.wait_for(asyncio.gather(*jobs), timeout_s())
    except asyncio.TimeoutError:
        _note_error("timeout")
        _count_turn(owner, "fact-judge-timeout")
        return None
    except Exception as e:  # failsoft-ok: the other rules decide
        _note_error(type(e).__name__)
        _count_turn(owner, "fact-judge-error")
        return None
    by_no = {i: (off, s) for i, off, s in sents}
    seen, out = set(), []
    for n, k in (x for r in res for x in r):
        if n not in seen:
            seen.add(n)
            out.append((n, by_no[n][0], by_no[n][1], k))
    return out


# -- the rule ----------------------------------------------------------------------------------------------------------------------

def _turn_signatures(snap, ctx):
    from routes import chat_helpers as ch
    from src.one_check_rules.scene import live_signature
    return ch._LAST_BEAT_SIG.get(ch._desync_key(getattr(ctx, "owner", None))), live_signature(snap)


def over_rate() -> bool:
    """True when the judge has already found something on more than the allowed share of the last RATE_WINDOW judged turns."""
    with _lock:
        n = len(_TURNS)
        hits = sum(_TURNS)
    return n >= 20 and hits / n > max_rewrite_rate()


async def judge_hits(text: str, snap: dict, ctx):
    if not enabled():
        return []
    before, live = _turn_signatures(snap, ctx)
    sheet = fact_sheet(snap, before=before, live=live, outcomes=getattr(ctx, "tool_outcomes", ()) or ())
    got = await judge(text, sheet, owner=getattr(ctx, "owner", None))
    if got is None:
        return []
    hits = [one_check.Hit(n, (off, off + len(s)), s.strip() or s, key=FRAME_KEY.get(k, ""), source=("ceremony", "house", "phase"), why=k) for n, off, s, k in got]
    if getattr(ctx, "attempt", 0) or UNMETERED.get():  # the re-check of the rewrite is not a new turn: never counted, and never let through by the rate limit
        return hits
    acting = one_check.rule_mode(RULE) == one_check.MODE_FINDING
    if acting and got and over_rate():  # past the allowed rewrite share: the turn ships, the findings are only counted here
        with _lock:
            _TURNS.append(True)
            _STATS["suppressed_by_rate"] = _STATS.get("suppressed_by_rate", 0) + 1
        return []
    with _lock:
        _TURNS.append(bool(got))
    return hits


def stats() -> dict:
    """Counts and latencies only (no text): for the journal, the admin view and the measurement."""
    with _lock:
        ms = sorted(_STATS["ms"])
        return {"calls": _STATS["calls"], "ok": _STATS["ok"], "errors": dict(_STATS["errors"]),
                "p50Ms": round(ms[len(ms) // 2]) if ms else None, "p95Ms": round(ms[min(len(ms) - 1, int(len(ms) * 0.95))]) if ms else None,
                "promptTokens": _STATS["prompt_tokens"], "completionTokens": _STATS["completion_tokens"],
                "costUsd": round(_STATS["cost_usd"], 6), "costUnknownCalls": _STATS["cost_unknown"],
                "turnsJudged": len(_TURNS), "turnsWithFindings": sum(_TURNS),
                "suppressedByRate": _STATS.get("suppressed_by_rate", 0), "maxRewriteRate": max_rewrite_rate()}


def reset_stats() -> None:
    with _lock:
        _STATS.update(calls=0, ok=0, errors={}, prompt_tokens=0, completion_tokens=0, cost_usd=0.0, cost_unknown=0, suppressed_by_rate=0)
        _STATS["ms"].clear()
        _TURNS.clear()
    _PRE.clear()


def register() -> None:
    one_check.register_rule(RULE, "outcome", judge_hits, mode=one_check.MODE_COUNT)  # acts when named in `game_one_check_go_live_rules` (the default)
