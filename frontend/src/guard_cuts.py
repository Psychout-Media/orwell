"""ORW-1208: every reply-guard cut is recorded and counted, so the cut rate is auditable.

A guard that deletes narration (a sentence, a speaker paragraph, the rest of a scene) calls ``record_cut``. The line carries the guard id, a short
hash of the removed text and the characters removed, never the text itself (narration is player and cast content). Each cut is also a RED-eligible
soft-failure event (``log_rings.record_soft_failure``) and is counted per guard in ``snapshot()``.

``record_cut`` also remembers, per owner, that a cut sentence carried a question to the player; the agent loop uses ``take_question_cut`` to ask the
model for one corrected re-voice instead of leaving the reply without its closing question. Fail-open: nothing here can hurt a turn.
"""
from __future__ import annotations

import contextvars
import hashlib
import logging
import re
import threading
import time
from typing import Dict, Optional

logger = logging.getLogger(__name__)
_lock = threading.Lock()
_counts: Dict[str, int] = {}
_chars: Dict[str, int] = {}
_question_cut: Dict[str, float] = {}
_turn_cuts: Dict[str, list] = {}   # owner -> the cut texts of the running turn (memory only, never logged), for the post-turn "was it voiced" checks
_last_guard: Dict[str, str] = {}   # sentence hash -> guard id of the latest cut (bounded), so the speaker-turn seam knows WHY a head was cut
_turn_chars: Dict[str, int] = {}
_MAX_TURN_CUTS = 40
_MAX_HASHES = 400
_MAX_GUARDS = 200
_QUESTION_TTL_S = 180.0


def sentence_hash(text: str) -> str:
    """Short stable hash of the whitespace-normalised text (12 hex chars)."""
    return hashlib.sha256(" ".join(str(text or "").split()).encode("utf-8", "replace")).hexdigest()[:12]


def _key(owner) -> str:
    return str(owner) if owner is not None else "default"


# ORW-1259 (R5-2): THE cut ledger. Every place that removes, withholds or replaces reply text calls `record_cut` (directly or through `agent_loop._note_cut` / `chat_helpers._record_guard_cut`,
# which both end here). One call = one journal line with the stable prefix LEDGER_PREFIX (rule, characters, round, turn id, rewrite flag; never text) and one count per rule in the pending
# ledger of the (owner, session), which `orwell_sync_ledger.record_turn` drains into the turn row (`cutLedger`) for the season accuracy report. The rule for the numbers: the characters
# a turn's lines add up to equal the characters the player did not get. Keyed by owner AND session (two sessions of one account never share a round, a turn id or a count); idle
# sessions are dropped after an hour and the map is capped.
LEDGER_PREFIX = "[orwell] cut-ledger"
_ctx_session: "contextvars.ContextVar[Optional[str]]" = contextvars.ContextVar("orwell_cut_ledger_session", default=None)
_turn_ctx: Dict[str, dict] = {}                      # (owner|session) -> {"turn": id, "round": n, "ts": t}
_ledger_pending: Dict[str, Dict[str, list]] = {}      # (owner|session) -> rule -> [cuts, chars], drained into the turn row
_ledger_total: Dict[str, Dict[str, list]] = {}        # (owner|session) -> rule -> [cuts, chars], since start
_ledger_touch: Dict[str, float] = {}
_MISMATCH_RULE = "round-text-mismatch"
_MAX_SESSIONS = 200
_IDLE_S = 3600.0


def _lkey(owner, session=None) -> str:
    sess = session if session is not None else _ctx_session.get()
    return f"{_key(owner)}|{'' if sess is None else str(sess)[:80]}"


def _prune_locked(now: float) -> None:
    stale = [k for k, t in _ledger_touch.items() if now - t > _IDLE_S]
    if len(_ledger_touch) - len(stale) > _MAX_SESSIONS:
        keep = sorted(_ledger_touch, key=_ledger_touch.get)[:len(_ledger_touch) - _MAX_SESSIONS]
        stale = list(set(stale) | set(keep))
    for k in stale:
        for book in (_turn_ctx, _ledger_pending, _ledger_total, _ledger_touch):
            book.pop(k, None)


def set_turn_context(owner, turn_id=None, round_no=None, session=None) -> None:
    """Remember the running turn's session, id and round for the next ledger lines of this (owner, session). Never raises."""
    try:
        if session is not None:
            _ctx_session.set(str(session))
        now = time.monotonic()
        with _lock:
            k = _lkey(owner, session)
            c = _turn_ctx.setdefault(k, {})
            if turn_id is not None:
                c["turn"] = str(turn_id)[:64]
            if round_no is not None:
                c["round"] = int(round_no)
            _ledger_touch[k] = now
            _prune_locked(now)
    except Exception:  # failsoft-ok: a context note never breaks the reply
        pass


def _ledger_write(rule: str, chars: int, owner, round_no, turn_id, rewrite, extra: str = "", *, session=None, save: bool = False) -> None:
    """The one writer: a journal line and a count. Own try: it can never raise into the reply path. `save`: the line comes from the save, after the turn's row was written: the count goes
    straight into that row (when it is this turn's row), else into the pending ledger."""
    try:
        k = _lkey(owner, session)
        now = time.monotonic()
        into_row = False
        with _lock:
            ctx = _turn_ctx.get(k) or {}
            rn = ctx.get("round") if round_no is None else round_no
            tid = ctx.get("turn") if turn_id is None else turn_id
            turn_tok = ctx.get("turn")
        if save:
            try:
                from src import orwell_sync_ledger as _led
                into_row = bool(_led.amend_cut_ledger(owner, turn_tok, rule, int(chars)))
            except Exception:  # failsoft-ok: falls back to the pending ledger
                into_row = False
        with _lock:
            _ledger_touch[k] = now
            books = (_ledger_total,) if into_row else (_ledger_pending, _ledger_total)
            for book in books:
                per = book.setdefault(k, {})
                per_rule = "overflow" if (rule not in per and len(per) >= _MAX_GUARDS) else rule
                row = per.setdefault(per_rule, [0, 0])
                row[0] += 1
                row[1] += int(chars)
        logger.warning("%s rule=%s chars=%d round=%s id=%s rewrite=%s%s", LEDGER_PREFIX, rule, int(chars),
                       "-" if rn is None else rn, tid or "-", "yes" if rewrite else "no", extra)
    except Exception:  # failsoft-ok: the audit record must never break the reply it describes
        pass


def record_save_cut(rule: str, chars: int, owner, session=None, msg_id=None, rewrite: bool = False, extra: str = "") -> None:
    """ORW-1259: a cut made by the SAVE (after the stream and after the turn's row): written straight into that turn's row. Never raises."""
    _ledger_write(rule, chars, owner, None, msg_id, rewrite, extra, session=session, save=True)


def record_round_text_mismatch(owner, stored_chars: int, rounds_chars: int, msg_id=None, session=None) -> None:
    """ORW-1259 (R5-3): the stored text and the joined round texts disagreed at save. One ledger line with both lengths; counted under its own rule name, in this turn's row. Never raises."""
    record_save_cut(_MISMATCH_RULE, abs(int(stored_chars) - int(rounds_chars)), owner, session, msg_id, True, f" stored={int(stored_chars)} rounds={int(rounds_chars)}")


def take_ledger(owner, session=None) -> Dict[str, dict]:
    """The pending ledger counts of this (owner, session) since the last call (consumed): {rule: {"cuts": n, "chars": n}}. The turn row takes them."""
    with _lock:
        per = _ledger_pending.pop(_lkey(owner, session), {})
    return {r: {"cuts": v[0], "chars": v[1]} for r, v in sorted(per.items())}


def restore_ledger(owner, session, taken: Dict[str, dict]) -> None:
    """Put counts taken for a row back when the row's durable write failed. Never raises."""
    try:
        with _lock:
            per = _ledger_pending.setdefault(_lkey(owner, session), {})
            for r, v in (taken or {}).items():
                row = per.setdefault(r, [0, 0])
                row[0] += int(v.get("cuts", 0))
                row[1] += int(v.get("chars", 0))
    except Exception:  # failsoft-ok
        pass


def ledger_snapshot(owner=None, session=None) -> Dict[str, dict]:
    """Counts since start, for one owner (optionally one session) or (owner None) summed over all: {rule: {"cuts": n, "chars": n}}. Read only."""
    with _lock:
        if owner is None:
            books = list(_ledger_total.values())
        elif session is not None:
            books = [_ledger_total.get(_lkey(owner, session), {})]
        else:
            pre = _key(owner) + "|"
            books = [v for k, v in _ledger_total.items() if k.startswith(pre)]
        out: Dict[str, list] = {}
        for per in books:
            for r, v in per.items():
                o = out.setdefault(r, [0, 0])
                o[0] += v[0]
                o[1] += v[1]
    return {r: {"cuts": v[0], "chars": v[1]} for r, v in sorted(out.items())}


# ORW-1271 (TC-0.12): these guards already feed `sentencesCut` themselves (`orwell_sync_ledger.note_guard_sample` at their own site, with the exact sentence count); every other guard that calls `record_cut`
# is counted here, so the one cut ledger and the sentence count can never disagree about which guard cut. A rewrite (the draft was replaced before anything was shown) and the check's whole-draft lines
# (`turn=False`) are not removals from a shown reply and are never counted.
_SENTENCES_COUNTED_AT_SITE = frozenset({"presence-wall", "invented-confession", "knowledge-wall", "role-claim", "player-voice", "comp-repeat"})
_SENTENCE_END = __import__("re").compile(r"[.!?]+[\"')\]]*(?:\s+|$)")


def _count_sentences(owner, guard: str, text, chars: int) -> None:
    """Feed one removal into the turn row's `sentencesCut`: the number of sentences in the removed text (at least one). Never raises."""
    try:
        t = str(text or "").strip()
        n = max(1, len(_SENTENCE_END.findall(t))) if t else 1
        from src import orwell_sync_ledger as _led
        _led.note_guard_sample(owner, guard, "cut", n, int(chars))
    except Exception:  # failsoft-ok: a count never breaks the reply it describes
        pass


def record_cut(guard_id: str, text: str, owner=None, *, corrected: Optional[str] = None, chars: Optional[int] = None,
               round_no=None, turn_id=None, rewrite: bool = False, session=None, turn: bool = True) -> None:
    """Record one guard cut: guard id, sentence hash, chars removed. Never logs the text. Never raises. `turn=False` (the one check's ledger lines: a draft that was replaced whole, not a cut) writes the ledger and the counts but adds nothing to the turn's cut totals, so it can never trip the heavy-cut re-voice."""
    try:
        n_chars = len(str(text or "")) if chars is None else int(chars)
        gid = str(guard_id)
        _ledger_write(gid, n_chars, owner, round_no, turn_id, rewrite, session=session)  # ORW-1259: the ledger line and count, first, in its own try
        with _lock:
            if gid not in _counts and len(_counts) >= _MAX_GUARDS:
                gid = "overflow"
            _counts[gid] = _counts.get(gid, 0) + 1
            _chars[gid] = _chars.get(gid, 0) + n_chars
            if turn:
                _turn_chars[_key(owner)] = _turn_chars.get(_key(owner), 0) + n_chars
                tl = _turn_cuts.setdefault(_key(owner), [])
                if len(tl) < _MAX_TURN_CUTS:
                    tl.append(str(text or ""))
                if len(_last_guard) >= _MAX_HASHES:
                    _last_guard.clear()
                _last_guard[sentence_hash(text)] = gid
                if gid != "house-awake":
                    _awake_speaker.pop(sentence_hash(text), None)  # ORW-1564: only a house-awake hold's own decision may keep a turn
                # ORW-1277: the speaker-turn seam reads a cut by the hash of the SENTENCE it sees (split at . ! ? and newlines, a closing quote riding with the next part), which can differ from the text a guard
                # recorded (a whole unit, or a sentence with its closing quote). Register the pieces under both splits so the cause of a cut is known to the seam.
                _t = str(text or "")
                _units = [u for u in re.findall(r"[^.!?\n]*(?:[.!?]+[\"\u201d\u2019')\]*_]*[ \t]*\n?|\n)|[^.!?\n]+$", _t) + re.split(r"(?<=[.!?\n])", _t) if u.strip()]
                for _u in _units[:16]:
                    _last_guard[sentence_hash(_u)] = gid
                if "?" in str(text or ""):
                    _question_cut[_key(owner)] = time.monotonic()
        if turn and not rewrite and gid not in _SENTENCES_COUNTED_AT_SITE:
            _count_sentences(owner, gid, text, n_chars)  # ORW-1271 (TC-0.12): every other guard's removed sentences feed the turn row's `sentencesCut` here, once
        from src import log_rings
        log_rings.record_soft_failure(f"guard:cut:{gid}", f"guard={gid} sha={sentence_hash(text)} chars={n_chars}", corrected=corrected, user=owner)
    except Exception:  # failsoft-ok: the audit record must never break the reply it describes
        pass


_would: Dict[str, int] = {}   # ORW-1360: rule name -> sentences an ordinary-chat rule WOULD have removed from game text (kept on a game turn; a count only)


def record_would_cut(rule: str, n: int = 1, owner=None) -> None:
    """ORW-1360: count sentences a rule that is off (or narrowed) on game turns would have matched. Rule name and number only, never the text; nothing is cut. Never raises."""
    try:
        if n <= 0:
            return
        with _lock:
            key = str(rule) if (str(rule) in _would or len(_would) < _MAX_GUARDS) else "overflow"
            _would[key] = _would.get(key, 0) + int(n)
        if True:  # ORW-1259: the ledger always journals a would-have-matched (nothing was cut; single-tenant has no owner), apart from the cut counts
            logger.info("%s-would rule=%s n=%d id=%s", LEDGER_PREFIX, key, int(n), (_turn_ctx.get(_lkey(owner)) or {}).get("turn") or "-")
    except Exception:  # failsoft-ok: a counter never breaks the reply
        pass


def would_snapshot() -> dict:
    with _lock:
        return dict(sorted(_would.items()))


def take_question_cut(owner) -> bool:
    """True once if a cut this turn removed a sentence carrying a question to the player (consumed, with a short expiry)."""
    try:
        with _lock:
            t = _question_cut.pop(_key(owner), None)
        return t is not None and (time.monotonic() - t) < _QUESTION_TTL_S
    except Exception:  # failsoft-ok: no retry offered
        return False


def take_turn_cuts(owner) -> list:
    """The texts the guards cut this turn (consumed). In memory only; the callers use them to ask whether a beat was VOICED by the model, never to show or log."""
    with _lock:
        _turn_chars.pop(_key(owner), None)
        return _turn_cuts.pop(_key(owner), [])


def turn_cut_chars(owner) -> int:
    """Characters the guards cut so far this turn (read only)."""
    with _lock:
        return _turn_chars.get(_key(owner), 0)


def heavy_cut(owner, shown_chars: int, *, min_cut: int = 200, ratio: float = 3.0) -> bool:
    """True when the guards removed most of the model's reply this turn (at least `min_cut` chars and `ratio` times what the player was shown): the answer is gone, not trimmed."""
    cut = turn_cut_chars(owner)
    return cut >= min_cut and cut >= ratio * max(0, int(shown_chars))


_awake_speaker: Dict[str, bool] = {}   # sentence hash -> whether the head sentence a house-awake hold cut was spoken by a houseguest the engine lists as AWAKE at that hold (True) or not (False)


def note_awake_speaker(text: str, awake: bool = True) -> None:
    """ORW-1564: the decision of the house-awake hold on `text`: True when the cut head sentence carried the tag of a houseguest the engine's own status lists as awake (and none it lists as asleep), False
    otherwise. EVERY hold writes one, so a later hold of the same sentence overwrites an earlier one (a houseguest who was awake then and is asleep now is not carried over). The speaker-turn seam reads it for the
    house-awake guard only, to keep the rest of an awake speaker's turn under a re-issued tag instead of dropping it whole. Fail-open: never raises."""
    try:
        with _lock:
            if len(_awake_speaker) >= _MAX_HASHES:
                _awake_speaker.clear()
            _t = str(text or "")
            _awake_speaker[sentence_hash(_t)] = bool(awake)
            for _u in re.split(r"(?<=[.!?\n])", _t)[:16]:
                if _u.strip():
                    _awake_speaker[sentence_hash(_u)] = bool(awake)
    except Exception:  # failsoft-ok: a missed note keeps the old whole-turn rule
        pass


def awake_speaker(text: str) -> bool:
    with _lock:
        return bool(_awake_speaker.get(sentence_hash(text)))


def cut_by(text: str) -> Optional[str]:
    """The id of the guard that last cut exactly this sentence, or None (not recorded: a structural cut such as the presence wall)."""
    with _lock:
        return _last_guard.get(sentence_hash(text))


def snapshot() -> dict:
    """{guard_id: {"cuts": n, "chars": n}} for the doctor / admin health."""
    with _lock:
        return {g: {"cuts": _counts[g], "chars": _chars.get(g, 0)} for g in sorted(_counts)}


def reset_for_tests() -> None:
    with _lock:
        _counts.clear()
        _chars.clear()
        _question_cut.clear()
        _turn_cuts.clear()
        _turn_chars.clear()
        _last_guard.clear()
        _awake_speaker.clear()
        _would.clear()
        _turn_ctx.clear()
        _ledger_pending.clear()
        _ledger_total.clear()
        _ledger_touch.clear()
