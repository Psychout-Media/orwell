"""ORW-1182 - a competition is told once. Two deterministic cuts on the narrator's reply while a staged competition is live:

1. a houseguest an EARLIER reply already voiced going out is not narrated falling again (a sentence that names them with a fall cue is cut);
2. a sentence that repeats VERBATIM one of the last five replies of this competition (or an earlier chunk of this same reply) is cut.

3. ORW-1189: a sentence that narrates the PLAYER'S OWN physical fall or failure in the second person ("you slip", "you lose your grip", "you go down") while a competition is live is cut:
the game reports the player's elimination as fact, the narrator never acts it out.

Engine truth is the only input: the exits come from the game state's competition floor (``ceremony.competition.out``), read at the END of every turn, so
"already voiced" means "out when the previous reply finished". ORW-1189: the end-of-turn hook also marks those exits as voiced in the ENGINE (``markCompetitionVoiced``,
persisted with the competition), and the first chunk of a turn after a restart re-seeds the memory ledger from the engine's ``told`` list. Pure functions plus a small
per-user memory ledger. Never raises into the turn; never touches game state beyond that one mark.
"""
from __future__ import annotations

import logging
import re
from collections import deque
from typing import Iterable, Optional

logger = logging.getLogger(__name__)

RECENT_REPLIES = 5
_MIN_WORDS = 4  # a short stock reply ("Okay.") is not a repeat worth cutting

_SENT_RE = re.compile(r".+?(?:[.!?…]+[\"”’')\]]*(?:\s+|$)|$)", re.S)
_FALL_RE = re.compile(
    r"\b(?:out|eliminat\w*|falls?|fell|falling|drops?|dropped|knocked|misses|missed|slips?|slipped|stumbl\w*|tumbl\w*|goes?\s+down|went\s+down|"
    r"steps?\s+(?:back|off|out)|stepped\s+(?:back|off|out)|loses|lost|disqualif\w*|splash\w*|crash\w*|wipes?\s*out|wiped\s+out|first\s+to\s+go|done)\b",
    re.I)


def split_sentences(text: str) -> list:
    """Sentences with their trailing whitespace kept, so ''.join(parts) == text."""
    return [m.group(0) for m in _SENT_RE.finditer(text or "") if m.group(0)]


def normalize(sentence: str) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", (sentence or "").lower()))


def _name_patterns(names: Iterable[str]) -> list:
    pats = []
    for n in names:
        n = str(n or "").strip()
        if not n:
            continue
        forms = {n}
        first = n.split()[0]
        if len(first) >= 3:
            forms.add(first)
        pats.append(re.compile(r"\b(?:" + "|".join(re.escape(f) for f in sorted(forms, key=len, reverse=True)) + r")\b"))
    return pats


# ORW-1189: the player's own physical fall or failure, acted out ("you slip", "you lose your footing", "you go down"). The plain report of the elimination ("you are out", "you've been eliminated")
# is a fact the game states and is NOT matched: no physical verb. Only second person, and only a present/past action by "you".
_PLAYER_FALL_RE = re.compile(
    r"\byou(?:'ve|\s+have|\s+had)?\s+(?:(?:almost|nearly|just|suddenly|finally)\s+)?"
    r"(?:slips?|slipped|stumbl\w*|tumbl\w*|trips?|tripped|falls?|fell|fallen|drops?|dropped|wobbl\w*|topples?|toppled|plunge[sd]?|splash\w*|crash\w*|"
    r"lose\s+(?:your|the)\s+(?:footing|balance|grip|hold)|lost\s+(?:your|the)\s+(?:footing|balance|grip|hold)|"
    r"miss(?:es|ed)?\s+(?:the|your|a)\s+\w+|go(?:es)?\s+down|went\s+down|let\s+go|lets\s+go|slide\s+off|slid\s+off|hit\s+the\s+(?:water|mud|ground|mat)|"
    r"come\s+off|came\s+off|give\s+way|gave\s+way)\b", re.I)
_PLAYER_FALL_QUOTE_RE = re.compile(r"[\"“][^\"”]*[\"”]")


def _narrates_player_fall(sentence: str) -> bool:
    """True when the sentence, outside quoted speech, has the narrator acting out the player's own fall in the second person."""
    return bool(_PLAYER_FALL_RE.search(_PLAYER_FALL_QUOTE_RE.sub(" ", sentence or "")))


def cut_repeats(text: str, told_names: Iterable[str], recent: Iterable[set], this_turn: Optional[set] = None, player_fall: bool = False) -> "tuple[str, list]":
    """Return (kept text, [(reason, sentence)...]). `recent` is an iterable of per-reply sets of normalized sentences (the last five replies);
    `this_turn` (mutated) holds the normalized sentences already let through earlier in this reply."""
    kept, dropped = repeat_drops(text, told_names, recent, this_turn, player_fall)
    if not dropped:
        return text, []
    return "".join(kept), dropped


def repeat_drops(text: str, told_names: Iterable[str], recent: Iterable[set], this_turn: Optional[set] = None, player_fall: bool = False) -> "tuple[list, list]":
    """ORW-1249 S8: the scan `cut_repeats` applies, as data: (the sentences it keeps, [(reason, sentence)...] it would drop). Removes nothing itself."""
    parts = split_sentences(text)
    if not parts:
        return [text], []
    pats = _name_patterns(told_names)
    seen = set().union(*recent) if recent else set()
    cur = this_turn if this_turn is not None else set()
    kept, dropped = [], []
    for p in parts:
        norm = normalize(p)
        words = len(norm.split())
        if player_fall and _narrates_player_fall(p):
            dropped.append(("player-fall", p.strip()))
            continue
        if pats and _FALL_RE.search(p) and any(pt.search(p) for pt in pats):
            dropped.append(("told-exit", p.strip()))
            continue
        if words >= _MIN_WORDS and (norm in seen or norm in cur):
            dropped.append(("verbatim", p.strip()))
            continue
        if words >= _MIN_WORDS:
            cur.add(norm)
        kept.append(p)
    return kept, dropped


class _Ledger:
    def __init__(self) -> None:
        self.told: set = set()
        self.recent: deque = deque(maxlen=RECENT_REPLIES)
        self.this_turn: set = set()
        self.live: bool = False  # a staged competition is live (even with nobody out yet): the player-fall cut applies


_LEDGERS: dict = {}


def _led(user) -> _Ledger:
    k = user if user else "_"
    if k not in _LEDGERS:
        _LEDGERS[k] = _Ledger()
    return _LEDGERS[k]


_HYDRATED: set = set()  # users whose ledger was already tried against the engine this competition (a restart empties it with the ledger)


def check_hits(user, text: str) -> "list":
    """ORW-1249 S8: what `screen` would cut from the WHOLE reply, as (reason, sentence), without touching the ledger: the told exits, the last five replies and the live flag are read,
    and the reply's own sentences are compared with each other only (a fresh set, so the draft's own stream pass cannot make it repeat itself)."""
    led = _LEDGERS.get(user if user else "_")
    if led is None or not (led.told or led.recent or led.live):
        return []
    return repeat_drops(text, set(led.told), [set(r) for r in led.recent], set(), led.live)[1]


def reset(user=None) -> None:
    _LEDGERS.pop(user if user else "_", None)
    _HYDRATED.discard(user if user else "_")


try:  # ORW-1206: last season's voiced exits and replies never cut this season's competition
    from src import orwell_engine as _oe_cr_reset
    _oe_cr_reset.on_season_reset(reset)
except Exception:  # failsoft-ok: the ledger is memory-only and keyed to a live competition
    logger.debug("ORW-1206: comp_repeat season-reset listener not registered", exc_info=True)


def screen(user, text: str, skip: Iterable[str] = (), rewrite: bool = False) -> "tuple[str, list]":
    """Cut one streamed chunk against the ledger. No ledger content (no earlier reply of a live competition) => the text is returned untouched.
    ORW-1249 S8: `skip` leaves a half to the one check: "fact" (a told exit, the player's own fall) and/or "verbatim" (a sentence of the last five replies).
    ORW-1580: `rewrite` is the one check's rewrite of a draft the player never saw, so the draft's own sentences are not "already said"."""
    try:
        led = _LEDGERS.get(user if user else "_")
        if led is None or not (led.told or led.recent or led.live):
            return text, []
        skip = set(skip or ())
        fact, verb = "fact" not in skip, "verbatim" not in skip
        return cut_repeats(text, led.told if fact else (), led.recent if verb else (), led.this_turn if (verb and not rewrite) else set(), led.live and fact)
    except Exception as e:  # failsoft-ok: a guard never gags a healthy turn
        logger.debug(f"[comp-repeat] screen skipped: {e}")
        return text, []


def comp_live(state) -> bool:
    """A staged competition floor is live in a game-state read."""
    try:
        return isinstance(((state or {}).get("ceremony") or {}).get("competition"), dict)
    except Exception:
        return False


def _names(rows) -> list:
    return [str(p.get("name")) for p in (rows or []) if isinstance(p, dict) and p.get("name")]


def seed_from_engine(user, state) -> None:
    """ORW-1189: after a restart the memory ledger is empty but the engine kept the competition and its told list. Re-seed the ledger (told exits + live flag) from a
    game-state read; the last-five sentence record is not persisted, so the verbatim cut starts again from this turn. No competition live: nothing is seeded."""
    try:
        if not comp_live(state):
            return
        comp = state["ceremony"]["competition"]
        told = set(_names(comp.get("told")))
        led = _led(user)
        led.live = True
        led.told |= told
    except Exception as e:  # failsoft-ok: bookkeeping only
        logger.debug(f"[comp-repeat] seed skipped: {e}")


async def ensure(user) -> None:
    """Called before a chunk is screened: once per user per empty ledger, read the engine's competition floor and re-seed from its persisted told list. Fail-soft."""
    k = user if user else "_"
    if k in _LEDGERS or k in _HYDRATED:
        return
    _HYDRATED.add(k)
    try:
        from src import orwell_engine as _oe
        seed_from_engine(user, await _oe.get_game_state(user=user))
    except Exception as e:  # failsoft-ok: bookkeeping only
        logger.debug(f"[comp-repeat] ensure skipped: {e}")


def comp_out_names(state) -> Optional[list]:
    """The names out of the live staged competition in a game-state read, or None when no competition floor is live (nothing out yet counts as none)."""
    try:
        comp = ((state or {}).get("ceremony") or {}).get("competition")
        if not isinstance(comp, dict):
            return None
        out = [str(p.get("name")) for p in (comp.get("out") or []) if isinstance(p, dict) and p.get("name")]
        return out or None
    except Exception:
        return None


def record_turn(user, narration: str, state) -> None:
    """End of a reply: if a staged competition is live with exits, fold this reply into the ledger (its exits become 'already voiced', its sentences
    join the last-five record); otherwise forget the competition entirely."""
    try:
        out = comp_out_names(state)
        if out is None and not comp_live(state):
            reset(user)
            return
        led = _led(user)
        led.live = True
        led.told = set(out or [])
        led.recent.append({n for n in (normalize(s) for s in split_sentences(narration or "")) if len(n.split()) >= _MIN_WORDS})
        led.this_turn = set()
    except Exception as e:  # failsoft-ok: bookkeeping only
        logger.debug(f"[comp-repeat] record skipped: {e}")


async def after_turn(narration: str, owner) -> None:
    """The live hook (end of every narrated turn): read the competition floor from the engine, then fold the reply in. Fail-soft."""
    try:
        from src import orwell_engine as _oe
        try:  # ORW-1189: the reply has ended - the engine records its competition exits as voiced (persisted), before the floor is read back
            await _oe.mark_competition_voiced(user=owner)
        except Exception as e:  # failsoft-ok: the memory ledger below still folds the reply in
            logger.debug(f"[comp-repeat] mark skipped: {e}")
        state = await _oe.get_game_state(user=owner)
        record_turn(owner, narration, state)
    except Exception as e:  # failsoft-ok: bookkeeping only
        logger.debug(f"[comp-repeat] hook skipped: {e}")
