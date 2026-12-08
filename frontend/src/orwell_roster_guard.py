"""ORW-1206 Fix B: no engine write may name a person who is not in THIS season's house.

Prod 2026-12-01: a scene recorded in the new season read "The player pulled Kai Torres aside for a one-on-one
conversation." Kai Torres was a season 1 houseguest. The engine checks every houseguest ID a write carries
(`recordInteraction` refuses a non-living initiator or witness) but takes the free-text `content` as given, and
it spreads that text into every witness's memory. So the ids were valid (`npc:11` exists in every season) and the
text named someone from another season.

This guard sits on the engine client's one write seam (`orwell_engine._call`), so every caller is covered: the
narrator's tool calls, the FE belts, the deferred-fold settle, plan-commit, the off-screen texture and the day
summary. For each guarded write it reads the people-bearing text and refuses it when it names a FORMER houseguest
(any name in this user's recent-seasons ledger) who is not on the CURRENT roster. A returner is on the current
roster, so naming them passes.

Cost: a text that names nobody in the recent-seasons ledger is a set lookup (no engine call). A text that names
someone in it (a former houseguest, or a current one, since the current season is in the ledger too) pays one roster
read (`getGameState`, a pure read the engine read cache serves) to tell a current houseguest or returner apart.

A refusal raises `UnknownHouseguestError` (the model's tool gets it back as a corrective error) and is logged as a
RED soft-fail (`roster-guard:unknown-houseguest`) with the method and the name. Never player chat.
"""

from __future__ import annotations

import logging
import re
from typing import Iterable, Optional

logger = logging.getLogger(__name__)


class UnknownHouseguestError(ValueError):
    """A write named someone who is not in this season's house. Retrying cannot fix it."""

    def __init__(self, method: str, names: list):
        self.method = method
        self.names = list(names)
        who = ", ".join(self.names)
        super().__init__(
            f"refused: {who} is not in this season's house (not on the current roster). "
            f"Name only the current houseguests (getGameState lists them) and record the scene again.")


def _texts(method: str, args) -> list:
    """The people-bearing free text of one engine write, or [] when the method carries none."""
    if not isinstance(args, dict):
        return []
    if method == "recordInteraction":
        vals = [args.get("content")]
    elif method == "recordOffscreenSceneTexture":
        vals = args.get("lines") if isinstance(args.get("lines"), list) else []
    elif method == "surfaceInformationTo":
        fact = args.get("fact")
        vals = [fact.get("content") if isinstance(fact, dict) else None]
    elif method == "recordDaySummary":
        vals = [args.get("text")]
    else:
        return []
    return [v for v in vals if isinstance(v, str) and v.strip()]


#: The writes the guard reads. A test pins this set against `_texts`.
GUARDED = frozenset({"recordInteraction", "recordOffscreenSceneTexture", "surfaceInformationTo", "recordDaySummary"})

_SENTENCE_START = re.compile(r"(?:^|[.!?:;\"“]\s*|\n\s*)$")


def _former_names(user: Optional[str]) -> list:
    try:
        from src import orwell_recent_seasons
        names = []
        for season in orwell_recent_seasons.seasons_for(user):
            names.extend(n for n in season.get("names", []) if isinstance(n, str))
        return names
    except Exception:  # failsoft-ok: no ledger means nothing is known to refuse; the id checks still stand
        return []


def _mentions(text: str, full_name: str, first_ok: bool) -> bool:
    """Does `text` name this person? The full name (any case), or the first name alone (exact case, whole word,
    not the first word of a sentence, where a capital proves nothing) when that first name is not also a
    current houseguest's."""
    if re.search(r"(?<![\w'])" + re.escape(full_name) + r"(?![\w'])", text, re.I):
        return True
    first = full_name.split()[0] if full_name.split() else ""
    if not first_ok or len(first) < 3:
        return False
    for m in re.finditer(r"(?<![\w'])" + re.escape(first) + r"(?![\w'])", text):
        if not _SENTENCE_START.search(text[:m.start()]):
            return True
    return False


def unknown_names(texts: Iterable[str], former: Iterable[str], current: Iterable[str]) -> list:
    """The former houseguests the texts name who are not on the current roster (pure; the guard's core)."""
    cur = [c for c in current if isinstance(c, str) and c.strip()]
    cur_full = {c.strip().casefold() for c in cur}
    cur_tokens = {t.casefold() for c in cur for t in c.split()}
    hits: list = []
    for name in dict.fromkeys(n.strip() for n in former if isinstance(n, str) and n.strip()):
        if name.casefold() in cur_full:
            continue  # a returner: on this season's roster
        first = name.split()[0]
        first_ok = first.casefold() not in cur_tokens
        if any(_mentions(t, name, first_ok) for t in texts):
            hits.append(name)
    return hits


def _candidates(texts: list, former: list) -> list:
    """Cheap pre-check: the former names whose full name or first name appears at all (no roster read)."""
    low = " ".join(texts).casefold()
    out = []
    for n in former:
        parts = n.split()
        if n.casefold() in low or (parts and len(parts[0]) >= 3 and parts[0].casefold() in low):
            out.append(n)
    return out


async def _current_names(user: Optional[str]) -> list:
    from src import orwell_engine
    gs = await orwell_engine.get_game_state(user=user)
    names = []
    for h in (gs or {}).get("house") or []:
        if isinstance(h, dict) and isinstance(h.get("name"), str):
            names.append(h["name"])
    player = (gs or {}).get("player")
    if isinstance(player, dict) and isinstance(player.get("name"), str):
        names.append(player["name"])
    return names


async def check_write(method: str, args, user: Optional[str]) -> None:
    """Raise `UnknownHouseguestError` when this write names a former houseguest who is not in this season's house.
    A write the guard does not read, or a text naming nobody from a past season, returns at once."""
    if method not in GUARDED:
        return
    texts = _texts(method, args)
    if not texts:
        return
    former = _former_names(user)
    cands = _candidates(texts, former)
    if not cands:
        return
    try:
        current = await _current_names(user)
    except Exception:  # failsoft-ok: no roster read means a returner cannot be told apart; refuse nothing on a guess
        logger.debug("[orwell] roster guard: roster read failed, write allowed", exc_info=True)
        return
    if not current:
        return  # no house yet (casting): nothing to check against
    bad = unknown_names(texts, cands, current)
    if not bad:
        return
    try:
        from src import log_rings
        log_rings.record_soft_failure("roster-guard:unknown-houseguest", f"{method} named {', '.join(bad)} (not on the current roster)",
                                      corrected="write-refused", user=user)
    except Exception:  # failsoft-ok: recorder-self; the refusal below still stands
        logger.warning("[orwell] roster guard refused %s naming %s user=%s", method, bad, user)
    raise UnknownHouseguestError(method, bad)
