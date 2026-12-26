"""ORW-1249 (contract step 4, slice S1): the frame of "one check before display, with rewrite". Slice S2 wires it (`src/one_check_turn.py`, called from the agent loop only under `one_check_active`).

What exists here: the finding record, the check context (ONE game-state snapshot per turn, read once and reused by the second check), the rule registry with a per-rule mode (`finding` enters the
rewrite, `count` is only counted), `run_check`, the whitelist correction builder, `rewrite_messages` and `plain_line`. Rules are plain functions registered with `register_rule`; they get the whole
text and the one snapshot and return `Hit` records. The setting `game_one_check` and its helper `one_check_active` live in `settings.py` and `agent_loop.py` (beside the hold helper).

Hidden engine state never leaves this module: a correction and the plain line are built ONLY from the whitelist below, the draft's sentence goes into the rewrite prompt (the narrator's own text)
and nowhere else, and a log line carries a rule name or a number, never text. Pure functions apart from the single snapshot read; no model call."""
from __future__ import annotations

import logging
import re
import threading
from typing import Any, Callable, Iterable, NamedTuple, Optional

logger = logging.getLogger(__name__)

MODE_FINDING, MODE_COUNT = "finding", "count"
# ORW-1285 (world first S10): a rule in `once` mode enters the FIRST check's rewrite and is only counted on the re-check, so what it finds asks for one rewrite and never, by itself, turns a reply into
# the plain line (a reply that leaves an arrival out is still better than a bare engine line in its place).
MODE_ONCE = "once"
RESULT_PASS, RESULT_FINDINGS, RESULT_UNREADABLE, RESULT_INACTIVE = "pass", "findings", "state_unreadable", "inactive"
FACT_KINDS = ("presence", "outcome", "part-of-day", "clock", "asleep", "bed", "count", "result", "schedule", "knowledge", "player-voice", "out-of-character", "must-voice", "canon", "speech-clock", "persona", "repeat", "bed-claim", "room-claim")
MAX_HITS_PER_RULE = 20  # ORW-1383: the most hits one rule may contribute in one check
MAX_REWRITE_FINDINGS = 6  # the rewrite note names at most this many sentences (the first ones, in text order)
_MAX_VALUE_CHARS, _MAX_LIST_ITEMS = 80, 12

# What the player may know, per fact class: the ONLY engine_fact keys a correction or the plain line may use. Votes not yet public, alliances and deals the player is not in, agendas, private
# reasons and who knows a secret are not here and never will be. Knowledge, player-voice and out-of-character corrections are content-free (no keys).
WHITELIST: "dict[str, tuple[str, ...]]" = {
    "presence": ("present", "out_of_earshot"), "asleep": ("asleep_here",), "part-of-day": ("part_of_day",), "clock": ("part_of_day",), "bed": ("beds",), "count": ("present_count",),
    "schedule": ("next_event", "next_event_when"), "outcome": ("hoh", "nominees", "veto_decision", "evicted", "competition_result", "no_promise"), "result": ("tool_outcome",),
    "knowledge": (), "player-voice": (), "out-of-character": (),
    "speech-clock": ("part_of_day",),  # ORW-1530: a houseguest's spoken time
    "bed-claim": ("beds", "player_bed_room"),  # ORW-1299: a narrated bed the engine does not hold for the player: the room's real beds and, if the player does own one, the room of it (names only)
    "room-claim": ("player_room",),  # ORW-1299: a narrated move the engine never made: the engine's own name for the player's room
    "repeat": (),  # ORW-1765: the correction is content-free: this reply is word for word an earlier reply of the narrator's
    "persona": (),  # ORW-1309: the correction is the houseguest's own public card line, passed as the subject and checked against the frame's own list
    "canon": (),  # ORW-1315: the correction is an established line the player already heard or can see, passed as the subject and checked against the frame's own list
    "must-voice": ("arrived", "left", "hoh_room_opened", "hoh_letter", "hoh_room_open", "heard_words"),  # ORW-1664: the houseguest picked to use the player's own words back (their name only; the words are never in a note).  # ORW-1286 (R2-3): the new HOH whose room opened this turn / whose photos and letter were shown / whose room is open to the house now. ORW-1285 (S10): the names the turn's world block told the narrator to voice as arriving or leaving (the block itself went to the narrator, so they are public)
}
PLAIN_KEYS = ("present", "part_of_day", "outcomes")  # plain_line reads these facts and no others


class Hit(NamedTuple):
    """What a rule returns for one contradicted sentence. A rule says WHICH fact its sentence contradicts (`key`: a whitelisted key of the rule's fact kind, "" = every whitelisted key of
    the kind; `subject`: for presence, the name the sentence places wrongly, used only if it appears in the sentence). It never supplies the VALUE: the frame reads that from the snapshot."""
    sentence_no: int
    span: "tuple[int, int]"
    sentence: str
    key: str = ""
    subject: str = ""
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
RULE_MODES: "dict[str, str]" = {}  # the registration table; a rule not listed runs in `count` mode. Promotion for players is the setting `game_one_check_go_live_rules` (see `rule_mode`)
_COUNTS: "dict[str, int]" = {}
_ERRORS: "dict[str, int]" = {}


def register_rule(name: str, fact_kind: str, fn: Callable[[str, dict, "CheckContext"], Iterable[Hit]], mode: Optional[str] = None) -> None:
    """Add a rule (same name again replaces it). `mode` sets its entry in RULE_MODES when given; otherwise the table decides and the default is `count`."""
    if fact_kind not in FACT_KINDS:
        raise ValueError("unknown fact kind")
    if mode is not None:
        if mode not in (MODE_FINDING, MODE_COUNT, MODE_ONCE):
            raise ValueError("unknown mode")
        RULE_MODES[name] = mode
    with _lock:
        _RULES[name] = Rule(name, fact_kind, fn)


def rule_kind(name: str) -> str:
    """The fact kind a registered rule judges ("" when unknown)."""
    with _lock:
        r = _RULES.get(name)
    return r.fact_kind if r else ""


def registered_rules() -> "tuple[str, ...]":
    with _lock:
        return tuple(_RULES)


LOOP_RULES = frozenset({"fact-judge", "canon-judge", "speech-clock", "narration-time", "persona-judge", "knowledge-paraphrase"})  # rules whose coroutine waits on the network
ONCE_RULES = frozenset({"must-voice", "speech-clock", "narration-time"})  # ORW-1285 / ORW-1530: promoted, these ask for one rewrite and never by themselves become the plain line
JUDGE_REDUNDANT = frozenset({"role-claim"})  # ORW-1249 C.2: the judge owns role and outcome claims; a name-plus-role pattern cannot read a quoted joke or a true negation


def rule_mode(name: str) -> str:
    """The rule's mode. A go-live rule (setting `game_one_check_go_live_rules`) is a finding; otherwise the table decides. With the fact judge on, a rule the judge makes redundant (`role-claim`) is count-only whatever either says."""
    if name in JUDGE_REDUNDANT and _judge_on():
        return MODE_COUNT
    if name in go_live_rules():
        return MODE_ONCE if name in ONCE_RULES else MODE_FINDING
    return RULE_MODES.get(name, MODE_COUNT)


def _judge_on() -> bool:
    try:
        from src.one_check_rules import fact_judge as _fj
        from src.settings import get_setting
        return _fj.OVERRIDE.get() is not None or bool(get_setting("game_one_check_judge", False))  # a measurement run forces the judge on for itself
    except Exception:  # failsoft-ok: no settings, the table decides
        return False


def go_live_rules() -> "tuple[str, ...]":
    """ORW-1249: the rules that act (and the ones the C.2 verdict scores), from the setting `game_one_check_go_live_rules`."""
    try:
        from src.settings import get_setting
        v = get_setting("game_one_check_go_live_rules", ["fact-judge", "scene-breaker", "player-voice", "knowledge-wall", "invented-confession", "tell-faithfulness", "presence-wall"])
        return tuple(str(x) for x in (v or ()) if str(x))
    except Exception:  # failsoft-ok: the default set
        return ("fact-judge", "scene-breaker", "player-voice", "knowledge-wall", "invented-confession", "tell-faithfulness", "presence-wall")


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


# ORW-1249 S10 (the knowledge wall's manifest joins the check's one read): a rule module may register a SIDE read, fetched once per check context alongside the state read and never again. Only
# a context built with the default reader runs them (tests pass their own `side_readers`). A side read that fails or times out is None in `ctx.side`: the rule decides what that means.
_SIDE_READERS: "dict[str, Callable[[Any], Any]]" = {}
SIDE_READ_TIMEOUT_S = 2.0
# A promoted rule in this set FAILS CLOSED: when it raises, the check cannot pass (the caller shows the plain line or the pause line, never the unjudged draft). The knowledge wall guards the
# Vault Wall: once it defers to the check, an unjudged reply must not reach the player.
FAIL_CLOSED_RULES = frozenset({"knowledge-wall"})


def register_side_reader(name: str, fn: "Callable[[Any], Any]") -> None:
    with _lock:
        _SIDE_READERS[str(name)] = fn


def fail_closed_error(res: "CheckResult") -> bool:
    """True when a promoted fail-closed rule raised in this check: its verdict cannot be a pass."""
    return any(r in FAIL_CLOSED_RULES and rule_mode(r) == MODE_FINDING for r in getattr(res, "errors", ()) or ())


READ_TIMEOUT_S = 1.0  # one bounded read, and the one retry of up to as long again (decision O3)
# Every top-level state field the two converted predicates read: the pre-display facts (`conflict_details` and what it calls, claim_commit) read the _STATE_FIELDS; the presence wall's
# `_presence_facts` also reads `walkedIn` (the walk-out exemption, ORW-1077); claim_commit reads `playerBed`. `beatSeq` is for the source line. A test derives this list from the predicates' source.
_SNAPSHOT_FIELDS = ("asleep", "daySchedule", "ceremony", "eviction", "whereabouts", "timeOfDay", "beatSeq", "walkedIn", "playerBed", "phase", "finished", "player", "clockLabel", "earlyMorning", "premiere", "week", "unpromised")  # S6: the time rules read the clock label; ORW-1249: the fact sheet states the week, as the measured boards did


async def _default_reader(owner: Any):
    """The cached public state when fresh, else ONE fetch of the engine's game state (single-flight through the read cache). None when there is no game."""
    from src import engine_read_cache
    from src.predisplay_check import _STATE_FIELDS
    fields = tuple(dict.fromkeys(tuple(_STATE_FIELDS) + _SNAPSHOT_FIELDS))
    st = engine_read_cache.peek("getGameState", owner, fields=fields)
    if st is not None:
        return st
    from src import orwell_engine
    full = await orwell_engine.get_game_state_polled(owner, timeout=READ_TIMEOUT_S)
    if not isinstance(full, dict) or full.get("started") is False:
        return None
    return {f: full[f] for f in set(_STATE_FIELDS) | set(_SNAPSHOT_FIELDS) if f in full}


class CheckContext:
    """One turn's check context. The game-state snapshot is read ONCE (`await snapshot()`) with a bound of READ_TIMEOUT_S; if that fails, `await read_again()` is the ONE retry (also bounded);
    after a success or after both attempts no further read ever happens, so the second check of a turn reuses the snapshot and performs NO read. `reader(owner)` returns the state dict or None
    (sync or async); the default fetches. `tool_outcomes`: plain public results of this turn's committed tool calls (supplied by the caller, read by the frame for `result` corrections)."""

    def __init__(self, owner: Any, game_mode: Any = "game", reader: Optional[Callable[[Any], Any]] = None, tools_called: Iterable[str] = (), tool_outcomes: Iterable[str] = (),
                 side_readers: "Optional[dict]" = None):
        self.owner, self.game_mode, self.tools_called = owner, game_mode, tuple(tools_called or ())
        self.tool_outcomes = tuple(str(o) for o in (tool_outcomes or ()))
        self._reader = reader or _default_reader
        self._side_readers = side_readers if side_readers is not None else (None if reader is None else {})
        self.side: dict = {}
        self._side_done = False
        self._state: Any = None
        self._first = self._retried = False
        self.reads = 0

    async def _try(self) -> Optional[dict]:
        self.reads += 1
        try:
            import asyncio
            st = self._reader(self.owner)
            if hasattr(st, "__await__"):
                st = await asyncio.wait_for(st, READ_TIMEOUT_S)
        except BaseException as e:  # failsoft-ok: an unreadable state is a distinct result, never a crash
            if isinstance(e, (KeyboardInterrupt, SystemExit)) or type(e).__name__ == "CancelledError":
                raise
            return None
        return st if isinstance(st, dict) else None

    async def _side(self) -> None:
        if self._side_done:
            return
        self._side_done = True
        import asyncio
        if self._side_readers is None:
            with _lock:
                readers = dict(_SIDE_READERS)
        else:
            readers = dict(self._side_readers)

        async def one(name, fn):
            try:
                v = fn(self.owner)
                if hasattr(v, "__await__"):
                    v = await asyncio.wait_for(v, SIDE_READ_TIMEOUT_S)
                self.side[name] = v
            except BaseException as e:  # failsoft-ok: a failed side read is None; the rule that needs it decides
                if isinstance(e, (KeyboardInterrupt, SystemExit)) or type(e).__name__ == "CancelledError":
                    raise
                self.side[name] = None
        await asyncio.gather(*(one(n, f) for n, f in readers.items()))

    async def snapshot(self) -> Optional[dict]:
        if not self._first:
            self._first = True
            import asyncio
            self._state, _ = await asyncio.gather(self._try(), self._side())
        return self._state

    async def read_again(self) -> Optional[dict]:
        """The one retry after an unreadable first read. A good snapshot is never replaced and a second retry never happens."""
        if self._first and self._state is None and not self._retried:
            self._retried = True
            self._state = await self._try()
        return self._state


def _public_value(v: Any) -> Any:
    if isinstance(v, (list, tuple)):
        return [str(x).strip()[:_MAX_VALUE_CHARS] for x in list(v)[:_MAX_LIST_ITEMS] if isinstance(x, (str, int)) and not isinstance(x, bool) and str(x).strip()]
    if isinstance(v, (str, int)) and not isinstance(v, bool):
        return str(v).strip()[:_MAX_VALUE_CHARS]
    return None


def public_fact(fact_kind: str, engine_fact: Optional[dict]) -> dict:
    """`engine_fact` reduced to the whitelisted keys of its class, with plain string / list-of-string values. Anything else is dropped."""
    out = {}
    for k in WHITELIST.get(fact_kind, ()):
        v = _public_value((engine_fact or {}).get(k))
        if v not in (None, "", []):
            out[k] = v
        elif k == "present" and v == [] and isinstance((engine_fact or {}).get(k), (list, tuple)) and not (engine_fact or {}).get(k):
            out[k] = []  # ORW-1737: an empty room is a fact the correction can state
    return out


def _names(v: Any) -> "Optional[list[str]]":
    """Names from a list of names or of dicts with a `name` (the snapshot's natural shapes), or one name; None when the shape is unusable."""
    if isinstance(v, str):
        return [v.strip()] if v.strip() else None
    if not isinstance(v, (list, tuple)):
        return None
    out = []
    for x in v:
        n = x.get("name") if isinstance(x, dict) else x
        if isinstance(n, str) and n.strip():
            out.append(n.strip())
    return out if (out or not v) else None


def _marked(*nodes: Any) -> bool:
    """The snapshot marks a node as public: `announced` or `public` is True on it."""
    return any(isinstance(n, dict) and (n.get("announced") is True or n.get("public") is True) for n in nodes)


_UNPROMISED = {"nomination": "keep you off the block", "veto": "use the veto on you"}


def unpromised_lines(snap: Optional[dict]) -> "list[str]":
    """ORW-737: one short line per houseguest the engine says has made the player no promise (`unpromised`). A closed pair of decisions; anything else is dropped."""
    items = snap.get("unpromised") if isinstance(snap, dict) else None
    return [f"{str(u['name']).strip()} has not promised to {_UNPROMISED[u['about']]}" for u in (items if isinstance(items, list) else [])
            if isinstance(u, dict) and u.get("about") in _UNPROMISED and str(u.get("name") or "").strip()]


def snapshot_facts(snap: Optional[dict], ctx: Optional[CheckContext] = None) -> dict:
    """The player-knowable projection of the snapshot, keyed by whitelist key. A key is present only when the snapshot says it and, for a result that is announced to the house (HOH,
    nominees, veto decision, evictee), only when the snapshot MARKS it public (`announced` / `public` True; the veto decision counts once `decision.made` is True). Everything else is absent."""
    s = snap if isinstance(snap, dict) else {}
    out: dict = {}
    wh = s.get("whereabouts") if isinstance(s.get("whereabouts"), dict) else {}
    here = _names(wh.get("present")) if "present" in wh else None
    if here is not None:
        out["present"], out["present_count"] = here, len(here)
        far = [str(p["name"]).strip() for p in (wh.get("present") or []) if isinstance(p, dict) and p.get("outOfEarshot") is True and str(p.get("name") or "").strip()]
        if far:  # ORW-1737: in the room, but at the far end of a big room: seen, never heard (the presence wall flags their SPEECH)
            out["out_of_earshot"] = far
    if isinstance(wh.get("room"), str) and wh["room"].strip():  # ORW-1299: the engine's own name for the player's room (the themed name when the house has one)
        rn = wh.get("roomNames") if isinstance(wh.get("roomNames"), dict) else {}
        out["player_room"] = str(rn.get(wh["room"]) or "the " + wh["room"].strip().replace("-", " "))
    if wh.get("playerBed") or s.get("playerBed"):
        pb = wh.get("playerBedRoom")
        if isinstance(pb, str) and pb.strip():
            rn = wh.get("roomNames") if isinstance(wh.get("roomNames"), dict) else {}
            out["player_bed_room"] = str(rn.get(pb) or "the " + pb.strip().replace("-", " "))
    asleep = _names(s.get("asleep")) if "asleep" in s else None
    if asleep:
        out["asleep_here"] = asleep
    pod = s.get("timeOfDay")
    if isinstance(pod, str) and pod.strip():
        out["part_of_day"] = pod.strip()
    beds = wh.get("beds")
    if _names(beds):
        out["beds"] = _names(beds)
    sched = s.get("daySchedule") if isinstance(s.get("daySchedule"), dict) else {}
    if isinstance(sched.get("next"), str) and sched["next"].strip():
        out["next_event"] = sched["next"].strip().replace("-", " ")
    cer = s.get("ceremony") if isinstance(s.get("ceremony"), dict) else {}
    veto = cer.get("veto") if isinstance(cer.get("veto"), dict) else {}
    dec = veto.get("decision") if isinstance(veto.get("decision"), dict) else {}
    if isinstance(cer.get("hoh"), dict) and _marked(cer["hoh"], cer) and _names([cer["hoh"]]):
        out["hoh"] = _names([cer["hoh"]])
    if _names(cer.get("nominees")) and _marked(cer, *[n for n in (cer.get("nominees") or [])]):
        out["nominees"] = _names(cer.get("nominees"))
    if dec.get("made") is True:
        used = dec.get("used") is True
        saved = (dec.get("saved") or {}).get("name") if isinstance(dec.get("saved"), dict) else None
        out["veto_decision"] = ("used" + (f" on {saved}" if saved else "")) if used else "not used"
    ev = s.get("eviction") if isinstance(s.get("eviction"), dict) else {}
    if isinstance(ev.get("evictee"), dict) and _marked(ev, ev["evictee"]) and _names([ev["evictee"]]):
        out["evicted"] = _names([ev["evictee"]])
    owed = unpromised_lines(s)
    if owed:  # ORW-737: who has made the player no promise
        out["no_promise"] = owed
    if ctx is not None and ctx.tool_outcomes:
        out["tool_outcome"] = list(ctx.tool_outcomes)
    if ctx is not None:  # ORW-1285 (S10): this turn's world block must-voice names (empty unless a world-first turn sent a block)
        try:
            from src import world_first_turn as _wft
            arrived, left = _wft.must_voice_names(ctx.owner)
            if arrived:
                out["arrived"] = sorted(arrived)
            if left:
                out["left"] = sorted(left)
            hw = _wft.heard_words_item(ctx.owner)  # ORW-1664: the picked phrase echo (the holder's name is public: the block went to the narrator)
            if hw:
                out["heard_words"] = [hw["name"]]
            hr = _wft.hoh_room_items(ctx.owner)  # ORW-1286 (R2-3): the crown's HOH-room facts the block handed over (public: the block went to the narrator)
            if hr:
                if "open" in hr["mustVoice"]:
                    out["hoh_room_opened"] = [hr["hoh"]]
                if "letter" in hr["mustVoice"]:
                    out["hoh_letter"] = [hr["hoh"]]
                if hr["open"]:
                    out["hoh_room_open"] = [hr["hoh"]]
        except Exception:  # failsoft-ok: no block items, no must-voice facts
            pass
    return public_fact_all(out)


def public_fact_all(f: dict) -> dict:
    """Value hygiene for a whole projection (same rules as `public_fact`, over every whitelisted key of every class)."""
    allowed = {k for ks in WHITELIST.values() for k in ks}
    out = {k: v for k, v in ((k, _public_value(v)) for k, v in f.items() if k in allowed) if v not in (None, "", [])}
    if isinstance(f.get("present"), (list, tuple)) and not f["present"]:
        out["present"] = []  # ORW-1731/1737: nobody else awake here is a FACT (the plain line says it, the presence correction names it), not a missing list
    return out


def _join(v: Any) -> str:
    items = v if isinstance(v, list) else [v]
    items = [str(i) for i in items if not isinstance(i, bool) and str(i)]  # ORW-1383: a boolean in a list is never printed as "True"
    return items[0] if len(items) == 1 else (", ".join(items[:-1]) + " and " + items[-1] if items else "")


def _content_free(n: int, announced: bool = True) -> str:
    # ORW-1383 (AA): no sentence number. The rewrite note quotes the sentence right before this line and numbers its items in its own order, and a rule's
    # sentence_no comes from that rule's splitter, so "sentence (3)" beside item (1) could point the model at the wrong sentence. `n` stays for the finding's log fields.
    if not announced:
        return "this sentence states a result that has not been announced; leave it out."
    return "this sentence states what the game does not support; leave it out."


_ANNOUNCED_KEYS = ("hoh", "nominees", "veto_decision", "evicted", "competition_result")


def build_correction(fact_kind: str, engine_fact: Optional[dict], sentence_no: int, subject: str = "") -> str:
    """ONE plain line built only from the whitelisted keys of `fact_kind` in `engine_fact` (the frame's own projection). A class with no keys (knowledge, player-voice, out-of-character)
    gets a content-free line; so does a result class whose value is not there (not announced)."""
    f = public_fact(fact_kind, engine_fact)
    n = int(sentence_no)
    if fact_kind == "player-voice":  # ORW-1253: Ryne's rule, the game never speaks for the player. Content-free: it names no words, only what to leave to the player
        return ("this sentence speaks, acts, feels or decides for the player; leave it out. The player's words, moves, feelings and choices are only what they typed: "
                "end where they would next speak or choose.")
    if fact_kind in ("knowledge", "out-of-character"):
        return _content_free(n)
    if fact_kind == "repeat":  # ORW-1765: the whole reply is an earlier reply again; the engine's beat for this turn is in the conversation above
        return ("this reply is word for word one of your earlier replies. Do not reuse it: voice what the game gives you THIS turn (the newest beat and the player's newest message above), "
                "in new words, as a scene that moves on.")
    if fact_kind == "canon" and subject:
        return f"this contradicts what is already established ({subject.rstrip('.')}). Keep to that; new detail that fits it is welcome."
    if fact_kind == "persona":  # ORW-1309: a houseguest out of voice: the correction is the card line (a public card, already on the roster), never the model's words
        return (f"this has a houseguest out of voice ({subject.rstrip('.')}). Keep them to how they are; a change in them has to be shown, not announced." if subject else _content_free(n))
    if fact_kind == "must-voice":  # an omission: no sentence of the reply is wrong, something the game says happened is missing
        if subject and subject in (f.get("arrived") or []):
            return f"{subject} came into the room this turn: show them arriving, in a clause, before anything else happens."
        if subject and subject in (f.get("left") or []):
            return f"{subject} left the room this turn: show them going, in a clause, before anything else happens."
        if subject and subject in (f.get("hoh_room_opened") or []):
            return f"{subject} won Head of Household and their room was opened to the whole house this turn: show the house going up to it, in a clause, before anything else happens."
        if subject and subject in (f.get("hoh_letter") or []):
            return f"{subject}'s photos and letter from home were shown in their HOH room this turn: show that moment, in a clause."
        if subject and subject in (f.get("heard_words") or []):
            return f"{subject} had heard the player's own words second-hand and was to use them back, once: have {subject} say them now, in their own voice, word for word, in a clause."
        if subject and subject in (f.get("hoh_room_open") or []):
            return f"{subject}'s HOH room is open to the house right now: it is not shut, locked or empty."
        return "show every arrival and departure the THIS TURN block lists, once, before anything else happens."
    if fact_kind == "bed-claim":  # ORW-1299: an unbacked claim means the engine holds no bed for the player (claim_commit.backed); the correction is closed engine truth, never a script
        base = ("the player does not hold a bed: no bed is theirs yet, so nobody claims, takes or sleeps in one for them" if not f.get("player_bed_room")
                else f"the player's own bed is in {f['player_bed_room']}; no other bed is theirs, so nobody claims or takes another for them")
        beds = f" The beds in this room are: {_join(f['beds'])}." if f.get("beds") else ""
        return base + ". Show the beds as they are; the player can ask for one again." + beds
    if fact_kind == "room-claim":  # ORW-1299: the narration moved the player; the engine did not
        return ((f"the player is in {f['player_room']} and has not gone anywhere else; keep them there. They can ask to move again." if f.get("player_room")
                 else "the player has not gone anywhere else; keep them where the game has them. They can ask to move again."))
    if not f:
        return _content_free(n, announced=fact_kind != "outcome")
    if fact_kind == "presence" and subject and subject in (f.get("out_of_earshot") or []):  # ORW-1737: the wall flagged their words, not their place
        near = [x for x in (f.get("present") or []) if x not in f["out_of_earshot"]]
        return (f"{subject} is at the far end of the room, out of earshot of the player: what they say cannot be heard, so leave their words out"
                + (f" (the people here who can be heard are {_join(near)})." if near else "."))
    if fact_kind == "presence" and "present" in f:
        # ORW-1737: never "X is not here" next to a list that holds X (the 12-20 kit capture: two corrections that told the rewriter both at once); say only who is in the room
        who = f"{subject} is not here. " if (subject and subject not in (f.get("present") or [])) else ""
        if not f["present"]:
            return who + "nobody else is awake here with the player."
        return who + f"the only people here with the player are {_join(f['present'])}."
    if fact_kind == "asleep" and "asleep_here" in f:
        return f"{_join(f['asleep_here'])} {'is' if len(f['asleep_here']) == 1 else 'are'} asleep here and cannot speak or act."
    if fact_kind in ("part-of-day", "clock") and "part_of_day" in f:
        return f"it is {f['part_of_day']}; the house has no clocks, so name the part of the day, never an hour."
    if fact_kind == "speech-clock" and "part_of_day" in f:
        return (f"the house has no clocks, so nobody in it can know the time: the speaker says it loosely, in words that fit the {f['part_of_day'].replace('-', ' ')}, "
                "never as an hour or a clock reading.")
    if fact_kind == "bed" and "beds" in f:
        return f"the beds in this room are: {_join(f['beds'])}."
    if fact_kind == "count" and "present_count" in f:
        return f"there are {f['present_count']} people here with the player."
    if fact_kind == "schedule" and "next_event" in f:
        return f"the next event is {f['next_event']}" + (f" ({f['next_event_when']})." if "next_event_when" in f else ".")
    if fact_kind == "result" and "tool_outcome" in f:
        return f"what happened: {_join(f['tool_outcome'])}."
    if fact_kind == "outcome" and "no_promise" in f:
        return (f"sentence ({n}) has someone promise what they have not: {_join(f['no_promise'])}. They do not commit either way, in their own manner: no promise, no handshake, "
                "no word on it.")
    if fact_kind == "outcome":
        return "the public facts are " + "; ".join(f"{k.replace('_', ' ')}: {_join(v)}" for k, v in f.items()) + "."
    return _content_free(n)


def _validate_hit(h: Any, text: str) -> Hit:
    if not isinstance(h, Hit):
        raise TypeError("hit")
    n, sp = h.sentence_no, h.span
    if not isinstance(n, int) or isinstance(n, bool) or n < 0:
        raise ValueError("sentence_no")
    omission = h.sentence == "" and sp == (0, 0) and n == 0  # ORW-1285 (S10): a must-voice miss points at no sentence
    if not omission and not (isinstance(sp, tuple) and len(sp) == 2 and all(isinstance(x, int) and not isinstance(x, bool) for x in sp) and 0 <= sp[0] < sp[1] <= len(text)):
        raise ValueError("span")
    if not isinstance(h.sentence, str) or not isinstance(h.key, str) or not isinstance(h.subject, str) or not isinstance(h.source, tuple):
        raise TypeError("hit fields")
    return h


def _finding(r: Rule, h: Hit, facts: dict, text: str, beat: str, mode: str, attempt: int, established: "tuple[str, ...]" = ()) -> Finding:
    if r.fact_kind not in FACT_KINDS:
        raise ValueError("fact kind")
    keys = (h.key,) if h.key in WHITELIST[r.fact_kind] else tuple(k for k in WHITELIST[r.fact_kind] if k != "no_promise")  # ORW-737: only a promise finding carries it
    if r.fact_kind == "presence" and h.key == "present":
        keys += ("out_of_earshot",)  # ORW-1777: who is in the room travels with who is out of earshot in it, or the ORW-1737 correction never sees the far end (a real-engine test found it)
    fact = public_fact(r.fact_kind, {k: facts[k] for k in keys if k in facts})
    subj = h.subject.strip()[:_MAX_VALUE_CHARS] if (r.fact_kind == "presence" and h.subject.strip() and h.subject.strip() in h.sentence) else ""
    if r.fact_kind == "must-voice" and h.subject.strip() in sum((fact.get(k) or [] for k in WHITELIST["must-voice"]), []):
        subj = h.subject.strip()  # ORW-1285: the name must be one the block handed over (from the frame's own projection), never free text from the rule
    if r.fact_kind in ("canon", "persona") and h.subject in established:
        subj = h.subject
    return Finding(r.name, r.fact_kind, h.span, h.sentence_no, h.sentence, fact, tuple(str(x) for x in h.source) + (beat,),
                   build_correction(r.fact_kind, fact, h.sentence_no, subj), mode, int(attempt))


async def run_check(ctx: CheckContext, text: str, *, attempt: int = 0) -> CheckResult:
    """Run every registered rule over the whole `text` against the context's ONE snapshot (async: the snapshot may have to be fetched). Results: `inactive` (not a game turn: nothing
    runs), `pass` (no registered rule found anything in finding mode, including no rules at all), `findings`, `state_unreadable` (rules exist and the bounded read AND its one retry both
    failed: nothing was judged; the caller decides). Everything done with ONE rule's output (the call, validating each hit, building the finding and its correction) is inside that rule's try:
    a rule that raises or returns a malformed hit is counted as a rule error by name, contributes nothing, and never raises out of here, in either mode. A rule in `count` mode is counted
    and changes nothing. Correction values come from the snapshot's player-knowable projection, never from the rule."""
    if getattr(ctx, "game_mode", None) not in (True, "game"):
        return CheckResult(RESULT_INACTIVE, (), (), (), ())
    with _lock:
        rules = tuple(_RULES.values())
    if not rules or not (text or "").strip():
        return CheckResult(RESULT_PASS, (), (), (), ())
    snap = await ctx.snapshot()
    if snap is None:
        snap = await ctx.read_again()
    if snap is None:
        return CheckResult(RESULT_UNREADABLE, (), (), (), ())
    seq = snap.get("beatSeq")
    beat = f"beatSeq={seq}" if isinstance(seq, int) and not isinstance(seq, bool) else "beatSeq=?"
    found, counted, errors, ran = [], [], [], []
    try:
        facts = snapshot_facts(snap, ctx)
    except Exception:  # failsoft-ok: no projection means content-free corrections only
        facts = {}
    import asyncio
    import copy

    def _call(rule):
        """The rule's own work, run off the event loop (ORW-1493: the pre-display and presence scans of a long reply take hundreds of ms, and count rules run on every turn). An async rule reads only the
        snapshot, so it runs here too, except a LOOP_RULES one, whose coroutine goes back to be awaited on the loop."""
        got = rule.fn(text, copy.deepcopy(snap), ctx)
        if not hasattr(got, "__await__"):
            return list(got or ())
        if rule.name in LOOP_RULES:
            return got

        async def _await():
            return await got
        return list(asyncio.run(_await()) or ())
    try:
        from src.one_check_rules.canon_judge import established_lines
        established = tuple(established_lines(snap, ctx.side.get("canon"), text))
    except Exception:  # failsoft-ok: no list means content-free canon corrections
        established = ()
    try:
        from src.one_check_rules.persona_judge import voice_lines
        established = established + tuple(voice_lines(snap, text))  # ORW-1309: the persona rule's subject must be one of the frame's own card lines
    except Exception:  # failsoft-ok: no list means content-free persona corrections
        pass

    async def _on_loop(rule):
        got = rule.fn(text, copy.deepcopy(snap), ctx)
        return await got if hasattr(got, "__await__") else got

    ctx.attempt = int(attempt)  # ORW-1249: the fact judge's rewrite-rate limit counts turns, so it reads only the first check
    waiting = {r.name: asyncio.ensure_future(_on_loop(r)) for r in rules if r.name in LOOP_RULES}  # ORW-1315: the model judges wait on the network together, not one after the other
    for r in rules:
        ran.append(r.name)
        mode = rule_mode(r.name)
        if mode == MODE_ONCE:
            mode = MODE_FINDING if int(attempt) == 0 else MODE_COUNT  # ORW-1285: enters the first rewrite only
        try:
            out = await waiting.pop(r.name) if r.name in waiting else await asyncio.to_thread(_call, r)
            if hasattr(out, "__await__"):  # S2: a rule may be async (the presence adapter awaits the wall's own predicate)
                out = await out
            hits = [_validate_hit(h, text) for h in list(out or ())[:MAX_HITS_PER_RULE]]  # ORW-1383: a rule that returns hundreds of hits cannot flood the note
            made = [_finding(r, h, facts, text, beat, mode, attempt, established) for h in hits]
        except Exception:  # failsoft-ok: a broken rule must not break the turn; the name is all that is logged
            errors.append(r.name)
            with _lock:
                _ERRORS[r.name] = _ERRORS.get(r.name, 0) + 1
            logger.warning("[one-check] rule raised rule=%s", r.name)
            continue
        if mode == MODE_FINDING:
            found.extend(made)
        else:
            counted.extend(made)
            with _lock:
                _COUNTS[r.name] = _COUNTS.get(r.name, 0) + len(made)
    found.sort(key=lambda x: (x.span[0], x.rule))
    return CheckResult(RESULT_FINDINGS if found else RESULT_PASS, tuple(found), tuple(counted), tuple(errors), tuple(ran))


def _one_line(s: str) -> str:
    """One line, no double quotes, and no "(N)" marker of its own: the note numbers its sentences "(1)", "(2)", so a "(2) " inside narrator text must not read as a second numbering (ORW-1383)."""
    return re.sub(r"\((\d+)\)", r"[\1]", " ".join(str(s).replace('"', "'").split()))


def rewrite_messages(messages: "list[dict]", draft: str, findings: "Iterable[Finding]", limit: Optional[int] = None) -> "list[dict]":
    """The rewrite call's messages: the turn's own messages with tool turns flattened to plain text (so the call carries no tools), the draft as the assistant message, then ONE user note that
    names each contradicted sentence with its correction. New list; the caller's is untouched. Only `sentence` and `correction` of a finding are used. Zero findings raises ValueError:
    nothing to correct means no rewrite is asked for."""
    from src.predisplay_check import _flatten_tool_history
    items = list(findings)[:(MAX_REWRITE_FINDINGS if limit is None else max(1, int(limit)))]  # S2 passes its own cap (12); the default stays
    if not items:
        raise ValueError("rewrite_messages needs at least one finding")
    wrong = [f for f in items if f.sentence]
    missing = [f for f in items if not f.sentence]  # ORW-1285 (S10): omissions name no sentence
    lines = " ".join(f'({i}) "{_one_line(f.sentence)}" - {_one_line(f.correction)}' for i, f in enumerate(wrong, 1))
    gaps = " ".join(f"({i}) {_one_line(f.correction)}" for i, f in enumerate(missing, 1))
    note = ("Production note, not for the player. "
            + (("These sentences of your reply contradict the game: " + lines + " ") if wrong else "")
            + (("Your reply leaves out what the game says happened in the room this turn: " + gaps + " ") if missing else "")
            + "Write the whole reply again from its first word. Keep everything else that was right. Call no tools. Do not mention this note.")
    return _flatten_tool_history(messages) + [{"role": "assistant", "content": draft}, {"role": "user", "content": note}]


PLAIN_NOTHING = None  # plain_line's answer when no clause can be built: the caller uses the honest pause line


def plain_line(facts: Optional[dict], game_mode: Any = "game") -> Optional[str]:
    """The short plain line from engine facts only. `facts`: `present` (a list of names, a list of dicts with a name, or one name; [] = nobody else; missing or unusable = not said),
    `part_of_day` (text), `outcomes` (list of strings). Each clause is built only from a usable field; with no clause at all the answer is None (nothing can be said: use the pause line,
    never an invented "quiet room"). Also None for anything but a game turn. Never any draft text; other keys are ignored."""
    if game_mode not in (True, "game"):
        return None
    f = facts if isinstance(facts, dict) else {}
    parts = []
    names = _names(f.get("present")) if "present" in f else None
    if names is not None:
        if not names:
            parts.append("Nobody else is awake here with you right now.")
        else:
            parts.append(f"{_join(names[:_MAX_LIST_ITEMS])} {'is the only one' if len(names) == 1 else 'are the only ones'} here with you right now.")
    pod = f.get("part_of_day")
    pod = pod.strip()[:_MAX_VALUE_CHARS] if isinstance(pod, str) else ""
    if pod:
        parts.append(f"It is {pod}.")
    raw = f.get("outcomes")
    outs = [o.strip()[:_MAX_VALUE_CHARS] for o in (raw if isinstance(raw, (list, tuple)) else [raw]) if isinstance(o, str) and o.strip()][:_MAX_LIST_ITEMS]
    if outs:
        parts.append(_join(outs).rstrip(".") + ".")
    return " ".join(parts) if parts else PLAIN_NOTHING
