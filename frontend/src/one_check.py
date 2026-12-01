"""ORW-1249 (contract step 4, slice S1): the frame of "one check before display, with rewrite". DEAD CODE: nothing in the turn path imports this module yet.

What exists here: the finding record, the check context (ONE game-state snapshot per turn, read once and reused by the second check), the rule registry with a per-rule mode (`finding` enters the
rewrite, `count` is only counted), `run_check`, the whitelist correction builder, `rewrite_messages` and `plain_line`. Rules are plain functions registered with `register_rule`; they get the whole
text and the one snapshot and return `Hit` records. The setting `game_one_check` and its helper `one_check_active` live in `settings.py` and `agent_loop.py` (beside the hold helper).

Hidden engine state never leaves this module: a correction and the plain line are built ONLY from the whitelist below, the draft's sentence goes into the rewrite prompt (the narrator's own text)
and nowhere else, and a log line carries a rule name or a number, never text. Pure functions apart from the single snapshot read; no model call."""
from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Iterable, NamedTuple, Optional

logger = logging.getLogger(__name__)

MODE_FINDING, MODE_COUNT = "finding", "count"
RESULT_PASS, RESULT_FINDINGS, RESULT_UNREADABLE, RESULT_INACTIVE = "pass", "findings", "state_unreadable", "inactive"
FACT_KINDS = ("presence", "outcome", "part-of-day", "clock", "asleep", "bed", "count", "result", "schedule", "knowledge", "player-voice", "out-of-character")
MAX_REWRITE_FINDINGS = 6  # the rewrite note names at most this many sentences (the first ones, in text order)
_MAX_VALUE_CHARS, _MAX_LIST_ITEMS = 80, 12

# What the player may know, per fact class: the ONLY engine_fact keys a correction or the plain line may use. Votes not yet public, alliances and deals the player is not in, agendas, private
# reasons and who knows a secret are not here and never will be. Knowledge, player-voice and out-of-character corrections are content-free (no keys).
WHITELIST: "dict[str, tuple[str, ...]]" = {
    "presence": ("present",), "asleep": ("asleep_here",), "part-of-day": ("part_of_day",), "clock": ("part_of_day",), "bed": ("beds",), "count": ("present_count",),
    "schedule": ("next_event", "next_event_when"), "outcome": ("hoh", "nominees", "veto_decision", "evicted", "competition_result"), "result": ("tool_outcome",),
    "knowledge": (), "player-voice": (), "out-of-character": (),
}
PLAIN_KEYS = ("present", "part_of_day", "outcomes")  # plain_line reads these facts and no others


class Hit(NamedTuple):
    """What a rule returns for one contradicted sentence. `engine_fact` is filtered through the whitelist before it becomes part of a Finding."""
    sentence_no: int
    span: "tuple[int, int]"
    sentence: str
    engine_fact: dict
    source: "tuple[str, ...]" = ()  # the snapshot field names the rule read


class Finding(NamedTuple):
    """One contradiction, in memory for the turn only. `sentence` is the draft sentence (rewrite prompt only, never logged)."""
    rule: str
    fact_kind: str
    span: "tuple[int, int]"
    sentence_no: int
    sentence: str
    engine_fact: dict
    source: "tuple[str, ...]"
    correction: str
    mode: str
    attempt: int


class CheckResult(NamedTuple):
    result: str  # RESULT_*
    findings: "tuple[Finding, ...]"  # mode `finding` only: what enters the rewrite
    counted: "tuple[Finding, ...]"  # mode `count`: would-have-fired, changes nothing
    errors: "tuple[str, ...]"  # names of rules that raised (contained)
    rules: "tuple[str, ...]"  # names of rules that ran


class Rule(NamedTuple):
    name: str
    fact_kind: str
    fn: Callable[[str, dict, "CheckContext"], Iterable[Hit]]


_lock = threading.Lock()
_RULES: "dict[str, Rule]" = {}
RULE_MODES: "dict[str, str]" = {}  # the ONE mode table; a rule not listed runs in `count` mode; promotion is a one-line change here
_COUNTS: "dict[str, int]" = {}
_ERRORS: "dict[str, int]" = {}


def register_rule(name: str, fact_kind: str, fn: Callable[[str, dict, "CheckContext"], Iterable[Hit]], mode: Optional[str] = None) -> None:
    """Add a rule (same name again replaces it). `mode` sets its entry in RULE_MODES when given; otherwise the table decides and the default is `count`."""
    if fact_kind not in FACT_KINDS:
        raise ValueError("unknown fact kind")
    if mode is not None:
        if mode not in (MODE_FINDING, MODE_COUNT):
            raise ValueError("unknown mode")
        RULE_MODES[name] = mode
    with _lock:
        _RULES[name] = Rule(name, fact_kind, fn)


def registered_rules() -> "tuple[str, ...]":
    with _lock:
        return tuple(_RULES)


def rule_mode(name: str) -> str:
    return RULE_MODES.get(name, MODE_COUNT)


def reset_registry() -> None:
    """Empty the registry, the mode table and the counters (tests)."""
    with _lock:
        _RULES.clear(); _COUNTS.clear(); _ERRORS.clear()
    RULE_MODES.clear()


def stats() -> dict:
    """Counts since start: {"counted": {rule: n}, "errors": {rule: n}}. Numbers and rule names only."""
    with _lock:
        return {"counted": dict(_COUNTS), "errors": dict(_ERRORS)}


def ledger_id(rule: str) -> str:
    """The id a rule's finding takes in the cut ledger (`guard_cuts.record_cut(ledger_id(rule), "", owner, chars=<draft chars>, rewrite=True)`); the caller records it."""
    return "check-rewrite:" + str(rule)


def _default_reader(owner: Any):
    from src import engine_read_cache
    from src.predisplay_check import _STATE_FIELDS
    return engine_read_cache.peek("getGameState", owner, fields=_STATE_FIELDS)


class CheckContext:
    """One turn's check context. The game-state snapshot is read ONCE, on first use (`snapshot()`), and every later check of the same turn (the second check of a rewrite) reuses it: the
    reader is never called again, even when the first read failed (the caller decides on a retry by calling `read_again()`, which is the only other read). `reader(owner)` returns the state
    dict or None; the default is the engine read cache's fresh predisplay fields."""

    def __init__(self, owner: Any, game_mode: Any = "game", reader: Optional[Callable[[Any], Any]] = None, tools_called: Iterable[str] = ()):
        self.owner, self.game_mode, self.tools_called = owner, game_mode, tuple(tools_called or ())
        self._reader = reader or _default_reader
        self._state: Any = None
        self._read = False
        self.reads = 0

    def snapshot(self) -> Optional[dict]:
        if not self._read:
            self._read = True
            self.reads += 1
            try:
                st = self._reader(self.owner)
            except Exception:  # failsoft-ok: an unreadable state is a distinct result, never a crash
                st = None
            self._state = st if isinstance(st, dict) else None
        return self._state

    def read_again(self) -> Optional[dict]:
        """The one explicit retry after an unreadable first read (decision O3); a successful snapshot is never replaced."""
        if self._read and self._state is None:
            self._read = False
        return self.snapshot()


def _public_value(v: Any) -> Any:
    if isinstance(v, (list, tuple)):
        return [str(x).strip()[:_MAX_VALUE_CHARS] for x in list(v)[:_MAX_LIST_ITEMS] if isinstance(x, (str, int)) and str(x).strip()]
    if isinstance(v, (str, int)) and not isinstance(v, bool):
        return str(v).strip()[:_MAX_VALUE_CHARS]
    return None


def public_fact(fact_kind: str, engine_fact: Optional[dict]) -> dict:
    """The engine fact reduced to the whitelisted keys of its class, with plain string / list-of-string values. Anything else is dropped."""
    allowed = WHITELIST.get(fact_kind, ())
    out = {}
    for k in allowed:
        v = _public_value((engine_fact or {}).get(k))
        if v not in (None, "", []):
            out[k] = v
    return out


def _join(v: Any) -> str:
    items = v if isinstance(v, list) else [v]
    items = [str(i) for i in items if str(i)]
    return items[0] if len(items) == 1 else (", ".join(items[:-1]) + " and " + items[-1] if items else "")


def build_correction(fact_kind: str, engine_fact: Optional[dict], sentence_no: int) -> str:
    """ONE plain line built only from the whitelisted keys of `fact_kind`. A class with no keys (knowledge, player-voice, out-of-character) gets a content-free line."""
    f = public_fact(fact_kind, engine_fact)
    n = int(sentence_no)
    if fact_kind in ("knowledge", "player-voice", "out-of-character") or not f:
        return f"sentence ({n}) states what the game does not support; leave it out."
    if fact_kind == "presence" and "present" in f:
        return f"the only people here with the player are {_join(f['present'])}."
    if fact_kind == "asleep" and "asleep_here" in f:
        return f"{_join(f['asleep_here'])} {'is' if len(f['asleep_here']) == 1 else 'are'} asleep here and cannot speak or act."
    if fact_kind in ("part-of-day", "clock") and "part_of_day" in f:
        return f"it is {f['part_of_day']}; the house has no clocks, so name the part of the day, never an hour."
    if fact_kind == "bed" and "beds" in f:
        return f"the beds in this room are: {_join(f['beds'])}."
    if fact_kind == "count" and "present_count" in f:
        return f"there are {f['present_count']} people here with the player."
    if fact_kind == "schedule" and "next_event" in f:
        return f"the next event is {f['next_event']}" + (f" ({f['next_event_when']})." if "next_event_when" in f else ".")
    if fact_kind == "result" and "tool_outcome" in f:
        return f"what happened: {_join(f['tool_outcome'])}."
    if fact_kind == "outcome":
        parts = [f"{k.replace('_', ' ')}: {_join(v)}" for k, v in f.items()]
        return "the public facts are " + "; ".join(parts) + "."
    return f"sentence ({n}) states what the game does not support; leave it out."


def run_check(ctx: CheckContext, text: str, *, attempt: int = 0) -> CheckResult:
    """Run every registered rule over the whole `text` against the context's ONE snapshot. Results: `inactive` (not a game turn: nothing runs), `pass` (no registered rule found anything in
    finding mode, including no rules at all), `findings`, `state_unreadable` (rules exist but the snapshot could not be read: the caller decides, nothing was judged). A rule that raises is
    contained (counted, logged by name, skipped). A rule in `count` mode is counted and changes nothing."""
    if getattr(ctx, "game_mode", None) not in (True, "game"):
        return CheckResult(RESULT_INACTIVE, (), (), (), ())
    with _lock:
        rules = tuple(_RULES.values())
    if not rules or not (text or "").strip():
        return CheckResult(RESULT_PASS, (), (), (), ())
    snap = ctx.snapshot()
    if snap is None:
        return CheckResult(RESULT_UNREADABLE, (), (), (), ())
    seq = snap.get("beatSeq")
    beat = f"beatSeq={seq}" if isinstance(seq, int) and not isinstance(seq, bool) else "beatSeq=?"
    found, counted, errors, ran = [], [], [], []
    for r in rules:
        ran.append(r.name)
        try:
            hits = list(r.fn(text, snap, ctx) or ())
        except Exception:  # failsoft-ok: a broken rule must not break the turn; the name is all that is logged
            errors.append(r.name)
            with _lock:
                _ERRORS[r.name] = _ERRORS.get(r.name, 0) + 1
            logger.warning("[one-check] rule raised rule=%s", r.name)
            continue
        mode = rule_mode(r.name)
        for h in hits:
            fact = public_fact(r.fact_kind, h.engine_fact)
            f = Finding(r.name, r.fact_kind, tuple(h.span), int(h.sentence_no), str(h.sentence), fact, tuple(h.source) + (beat,),
                        build_correction(r.fact_kind, fact, h.sentence_no), mode, int(attempt))
            if mode == MODE_FINDING:
                found.append(f)
            else:
                counted.append(f)
                with _lock:
                    _COUNTS[r.name] = _COUNTS.get(r.name, 0) + 1
    found.sort(key=lambda x: (x.span[0], x.rule))
    return CheckResult(RESULT_FINDINGS if found else RESULT_PASS, tuple(found), tuple(counted), tuple(errors), tuple(ran))


def rewrite_messages(messages: "list[dict]", draft: str, findings: "Iterable[Finding]") -> "list[dict]":
    """The rewrite call's messages: the turn's own messages with tool turns flattened to plain text (so the call carries no tools), the draft as the assistant message, then ONE user note that
    names each contradicted sentence with its whitelisted correction. New list; the caller's is untouched. Only `sentence` and `correction` of a finding are used."""
    from src.predisplay_check import _flatten_tool_history
    items = list(findings)[:MAX_REWRITE_FINDINGS]
    lines = " ".join(f'({i}) "{f.sentence.strip()}" - {f.correction}' for i, f in enumerate(items, 1))
    note = ("Production note, not for the player. These sentences of your reply contradict the game: " + lines +
            " Write the whole reply again from its first word. Keep everything else that was right. Call no tools. Do not mention this note.")
    return _flatten_tool_history(messages) + [{"role": "assistant", "content": draft}, {"role": "user", "content": note}]


def plain_line(facts: Optional[dict], game_mode: Any = "game") -> Optional[str]:
    """The short plain line from engine facts only (`present`: names in the player's room or None when unknown, `part_of_day`, `outcomes`: public results of this turn's committed tool calls).
    Never empty, never any draft text. None for anything but a game turn (casting never gets it)."""
    if game_mode not in (True, "game"):
        return None
    f = public_fact("presence", {"present": (facts or {}).get("present")}) if (facts or {}).get("present") is not None else {}
    names = f.get("present")
    if names:
        verb = "is the only one" if len(names) == 1 else "are the only ones"
        parts = [f"{_join(names)} {verb} here with you right now."]
    elif (facts or {}).get("present") == []:
        parts = ["Nobody else is here with you right now."]
    else:
        parts = ["The room is quiet for a moment."]
    pod = _public_value((facts or {}).get("part_of_day"))
    if pod:
        parts.append(f"It is {pod}.")
    outs = _public_value((facts or {}).get("outcomes"))
    if outs:
        parts.append(_join(outs) + ".")
    return " ".join(parts)
