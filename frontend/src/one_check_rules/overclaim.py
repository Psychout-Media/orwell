"""One check, slice S9 (ORW-1249): the round-end overclaim belt (`chat_helpers.enforce_grounded_draft`) as rules of the one check. COUNT mode; the belt still runs while any is a count.

The belt's outcome half is S5's `outcome-claim`. What it adds, and what this slice carries:
- `overclaim-absent` (fact `outcome`): in a pre-ceremony (premiere-class) phase, a sentence that states an HOH win, a nomination, a veto win, an eviction or vote result, or a season winner
  while that board state does not exist at all (`chat_helpers._unbacked_outcome_absent`, judged per sentence against the board built from the check's one snapshot).
- `overclaim-met` (fact `outcome`): "you've met everyone" while the snapshot's premiere meet-list still has houseguests to introduce (`premiere.remaining`). Outside the premiere the engine
  sends no `premiere`, so there is nothing to contradict (the belt emits there too).

No read, no re-ground, no regenerate: the check reports, and only the turn's one rewrite (once promoted) acts on it."""
from __future__ import annotations

from src import one_check

ABSENT = "overclaim-absent"
MET = "overclaim-met"
RULES = (ABSENT, MET)
BELT_RULES = ("outcome-claim",) + RULES  # the belt stands down only when every family it covers is judged by the check


def _sentences(text):
    from src.one_check_rules.outcome import _sentences as s
    return s(text)


def absent_hits(text, snap, ctx):
    from routes import chat_helpers as ch
    from src.one_check_rules.scene import live_signature
    live = live_signature(snap)
    if not live:
        return []
    out = []
    for n, off, s in _sentences(text):
        if ch._unbacked_outcome_absent(s, live):
            out.append(one_check.Hit(n, (off, off + len(s)), s.strip(), source=("phase", "ceremony")))
    return out


def met_hits(text, snap, ctx):
    from routes import chat_helpers as ch
    prem = (snap or {}).get("premiere")
    if not isinstance(prem, dict) or not prem.get("remaining"):
        return []
    out = []
    for n, off, s in _sentences(text):
        if ch._MET_EVERYONE_RE.search(s):
            out.append(one_check.Hit(n, (off, off + len(s)), s.strip(), source=("premiere",)))
    return out


def register() -> None:
    one_check.register_rule(ABSENT, "outcome", absent_hits, mode=one_check.MODE_COUNT)
    one_check.register_rule(MET, "outcome", met_hits, mode=one_check.MODE_COUNT)
