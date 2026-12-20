"""ORW-1766: a reply that crowns a finalist (`won the season`, `winner of Big Brother`, `is crowned`) while the engine's finale is still being read out is a rule of the one check, fact kind
`outcome`, FINDING mode. A live finale had the narrator say a houseguest won the season at jury reveal 6 of 9 with the board still unfinished and no winner. The engine never hands the winner
early (`finaleView.winner` is null until `finished`); the narrator reasoned it from the votes read so far. With 9 jurors the fifth vote already settles the count, so the claim can be
arithmetically true. It is still ahead of the board: the engine crowns at `finished`, and a narration that runs ahead of it is the phantom the pre-emission guard cuts. So the rule keeps the
narration behind the board and gives the model the same one rewrite as any failed reply.

A hit needs all of: the snapshot's phase is a finale phase, `finished` is not true, the sentence is a committed crowning claim (the guard's winner pattern, past tense added, hypotheticals skipped),
and the sentence names an active houseguest of the snapshot's house (the finalists). Nothing here is a wordlist of names; the names come from the board. With no phase or house, nothing is a hit."""
from __future__ import annotations

import re

from src import one_check

RULE = "finale-crown"

_WON_RE = re.compile(r"\b(?:won|wins|has won)\s+(?:the\s+)?(?:season|big\s+brother)\b(?!['\u2019]s)", re.IGNORECASE)


def _names(snap) -> "list[str]":
    out = []
    for h in snap.get("house") or []:
        if isinstance(h, dict) and (h.get("status") or "active") == "active" and isinstance(h.get("name"), str) and h["name"].strip():
            out.append(h["name"].strip())
    return out


def _names_sentence(names, sentence) -> bool:
    """True when the sentence names a finalist: the full name or any one name token (a first name is how the narrator says it), on word boundaries."""
    for n in names:
        for tok in {n, *n.split()}:
            if re.search(r"(?<!\w)" + re.escape(tok) + r"(?!\w)", sentence, re.IGNORECASE):
                return True
    return False


def finale_crown_hits(text, snap, ctx):
    from routes import chat_helpers as ch
    from src.one_check_rules.outcome import _sentences
    if not isinstance(snap, dict) or snap.get("finished") or not str(snap.get("phase") or "").lower().startswith(ch._FINALE_PHASES):
        return []
    names = _names(snap)
    if not names:
        return []
    out = []
    for i, off, s in _sentences(text or ""):
        if not s.strip() or not _names_sentence(names, s):
            continue
        if ch._committed_claim(ch._CLAIM_WINNER_RE, s) or ch._committed_claim(_WON_RE, s):
            out.append(one_check.Hit(i, (off, off + len(s)), s.strip(), source=("phase", "finished", "house")))
    return out


def register() -> None:
    one_check.register_rule(RULE, "outcome", finale_crown_hits, mode=one_check.MODE_FINDING)
