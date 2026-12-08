"""ORW-1247 S9 (TC-2.10, world first): the web tier reads the player's CALL for a houseguest who is in another room and hands it to the engine's summon rule (`summonHouseguest`); the engine decides.

What counts as a call is exactly the closed set the zones fix (ORW-1357, branch audit/zones, rules A to I) settled on, and nothing else: the houseguest ADDRESSED at the very start of the message ("Wren, come here"),
or a first-person ACTION form with the houseguest as its object ("I call / wave / beckon / motion X over", "I ask / invite / tell X to come over / join me / join us / sit with me"), stated plainly now. Nothing inside
quotation marks counts, a denying, asking, supposing, intending, reporting or time-shifted clause counts for nothing, "stay where you are" and its kind move nobody, and a name merely MENTIONED summons nobody. These two
readers are copies of that fix's `addressed_id`, `call_over_ids` and `act_clauses` (working tree of 2026-12-01 06:30Z, the third pass), kept here so this slice stands alone on its base; when the zones branch merges the
copies are replaced by an import of those functions (ORW-1247). This module adds no pattern of its own. It only decides WHO is in another room (the zones rule owns the same room, another zone).

Runs only under `world_first_enabled()` (one engine call per live message at most); with the setting off nothing here is reached. Never raises.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Optional

logger = logging.getLogger(__name__)

_GREETING = r"(?:hey|hi|hello|yo|okay|ok|so|well|um|oh|sorry|excuse me)"
_DENY_RE = re.compile(r"\b(?:don'?t|do not|never|won'?t|will not|not|no one|nobody|can'?t|cannot|shouldn'?t)\b", re.I)
_STAY_RE = re.compile(r"\b(?:stay (?:where you are|there|put|right there)|stay\b|don'?t come|do not come|wait (?:there|here|a (?:sec|second|minute|moment))|never ?mind|not you|talk to you later|i'?ll talk to you later|hold on|hang on|one moment)\b", re.I)
_QUOTED_RE = re.compile(r'"[^"]*"|“[^”]*”|‘[^’]*’(?=\W|$)')
_HEDGE_RE = re.compile(r"\b(?:if|when|whether|should|would|could|might|may|maybe|perhaps|want to|wanna|going to|gonna|about to|thinking (?:of|about)|let me know|i'?ll|i will|i'?d|shall)\b", re.I)
_LATER_RE = re.compile(r"\b(?:earlier|yesterday|before|ago|already|later|tomorrow|tonight|someday|soon|next time|last (?:night|week|time)|once)\b", re.I)
_REPORT_RE = re.compile(r"\b(?:told|said|says|asked|thought|wished|hoped|promised|heard|swore|wondered)\b", re.I)
_CALL_FORMS = (
    r"(?:i\s+)?(?:call|wave|beckon|motion|signal)\s+NAME\s+over\b",
    r"(?:i\s+)?(?:call|wave|beckon|motion|signal)\s+over\s+NAME\b",
    r"i\s+(?:ask|invite|tell)\s+NAME\s+to\s+(?:come\s+over|join\s+(?:me|us)|sit\s+with\s+(?:me|us))\b",
)


def _unquoted(text: str) -> str:
    return _QUOTED_RE.sub(" ", text)


def _name_alt(name: str) -> str:
    forms = {name, name.split()[0]}
    return "|".join(re.escape(f) for f in sorted(forms, key=len, reverse=True))


def addressed_id(text: Any, people: list) -> Optional[str]:
    """The id of the houseguest the message is ADDRESSED to (their name at the very start, optionally after one greeting word, then a comma, colon, dash, question or exclamation mark, or the name alone). An address that
    tells them to stay or not to come ("Wren, stay where you are") addresses nobody. Nothing inside quotation marks counts."""
    if not isinstance(text, str) or not text.strip():
        return None
    t = _unquoted(text)
    if not t.strip():
        return None
    for p in people:
        name = str(p.get("name") or "").strip()
        if not name:
            continue
        m = re.match(r"^\s*(?:" + _GREETING + r"[,!]?\s+)?(?:" + _name_alt(name) + r")(?:\s*[,:?!]|\s+[-–—]\s|\s*$)", t, re.I)
        if m:
            return None if _STAY_RE.search(t[m.end():]) else str(p.get("id"))
    return None


def act_clauses(text: Any) -> list:
    """The clauses (quoted speech removed) that state an act plainly: not a question, condition, intention, denial, earlier or later time, or reported speech."""
    if not isinstance(text, str) or not text.strip():
        return []
    out = []
    for c in re.findall(r"[^.!?;\n]+[.!?;\n]*", _unquoted(text)):
        body = c.strip()
        if not body or body.endswith("?") or _HEDGE_RE.search(body) or _DENY_RE.search(body) or _LATER_RE.search(body) or _REPORT_RE.search(body):
            continue
        out.append(body)
    return out


def call_over_ids(text: Any, people: list) -> list:
    """Ids of the houseguests the player CALLS OVER by a closed first-person action form, in the order named; X is the object of the form."""
    hits = []
    for ci, c in enumerate(act_clauses(text)):
        for p in people:
            nm = str(p.get("name") or "").strip()
            if not nm:
                continue
            alt = _name_alt(nm)
            for form in _CALL_FORMS:
                rx = form.replace("NAME", r"(?:" + alt + r")")
                m = re.search(r"(?<![\w'])" + rx, c, re.I)
                if m and (m.start() == 0 or re.match(r"i\b", m.group(0), re.I) or re.match(r"(?:(?:please|and|then|so|first)\s*,?\s*|i\s+(?:\w+\s+){0,3}(?:and|then)\s+)$", c[:m.start()], re.I)):
                    hits.append(((ci, m.start()), str(p.get("id"))))
                    break
    hits.sort(key=lambda h: h[0])
    out: list = []
    for _, hid in hits:
        if hid not in out:
            out.append(hid)
    return out


def called_in_other_room(text: Any, absent: list) -> Optional[str]:
    """The ONE houseguest (of those NOT in the player's room) the message calls, or None. The address is read first (as the zones fix does), then the first call-over form named. A houseguest the player names
    who is in the player's room is not in `absent`, so the same room is left to the zones rule."""
    if not absent:
        return None
    addressed = addressed_id(text, absent)
    if addressed:
        return addressed
    called = call_over_ids(text, absent)
    return called[0] if called else None


async def summon_before_narrator(text: Any, user: Optional[str], client_msg_id: Optional[str] = None, *, engine: Any = None) -> Optional[dict]:
    """World first only. Once per live message, after the player's own act and BEFORE the world settles: when the message calls a houseguest who is in ANOTHER room, ask the engine's summon rule. The engine keeps
    its answer (arrival, on the way, or not coming with a public cue) and the world block carries it to the narrator. Returns the engine's answer or None. Never raises."""
    try:
        from src.settings import world_first_enabled
        if not world_first_enabled() or not isinstance(text, str) or not text.strip() or not client_msg_id:
            return None
        if engine is None:
            from src import orwell_engine as engine  # type: ignore[no-redef]
        state = await engine.get_game_state(user=user)
        if not isinstance(state, dict) or state.get("started") is False:
            return None
        wa = await engine.whereabouts(user=user)
        if not isinstance(wa, dict):
            return None
        here = {str(p.get("id")) for p in (wa.get("present") or []) if isinstance(p, dict) and p.get("id")}
        absent = [{"id": str(h["id"]), "name": str(h["name"])} for h in (state.get("house") or [])
                  if isinstance(h, dict) and h.get("id") and h.get("name") and str(h.get("status") or "active") == "active" and str(h["id"]) not in here]
        from src import reading_intents as ri
        seen = ri.verdict(user, text)
        if seen is not None:  # ORW-1300: who the reading call says was called over; the word readers above stand down for this message
            away = {p["id"] for p in absent}
            called = [i for i in seen["called"] if i in away]  # ORW-1520: everyone called gets their own answer
        else:
            one = called_in_other_room(text, absent)
            called = [one] if one else []
        first = None
        for who in called:
            res = await engine.summon_houseguest(who, str(client_msg_id), user=user)
            if not isinstance(res, dict):
                continue
            if seen is not None and res.get("outcome") != "comes":
                ri.refuse(user, who)  # not coming, or not yet: the story never walks them in over the engine's answer
            logger.info("[orwell] summon user=%s outcome=%s lead=%s", user, res.get("outcome"), bool(res.get("lead")))  # outcome only, no names, no content
            first = first or res
        return first
    except Exception as exc:  # failsoft-ok: summon-fail-soft - a missed call costs one message; the engine keeps every fact
        try:
            from src import log_rings
            log_rings.record_soft_failure("summon:failed", exc, corrected="nobody is summoned this message; the world settles as it is", user=user)
        except Exception:  # failsoft-ok: the recorder itself is down
            logger.warning("[orwell] summon failed (fail-soft): %s", type(exc).__name__)
        return None
