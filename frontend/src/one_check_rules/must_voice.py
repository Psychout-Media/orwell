"""World first, slice S10 (ORW-1285 / TC-2.8, TC-2.9 rule): the world block's must-voice items are checked before display. Each arrival and departure the block told the narrator to voice
must be shown in the reply; one that is left out enters the one check's rewrite (mode `once`: the first check only, so a second miss leaves the reply as it is; a missed departure is then re-grounded
into the next turn by the exit check, ORW-1160). A departure uses the exit check's own predicate (`chat_helpers._exit_unvoiced`); an arrival is voiced when a sentence names the houseguest with an arrival cue (or the next sentence
carries the cue); someone who arrived asleep is voiced when named at all. Items moving as a group count as voiced when any one of them is. No block this turn, no items, no hits."""
from __future__ import annotations

import re

from src import one_check

RULE = "must-voice"

_ARRIVAL_CUE_RE = re.compile(
    r"\b(?:walk(?:s|ed|ing)?\s+(?:in|into|over|back|up)|come(?:s)?\s+(?:in|into|over|back|through|up)|came\s+(?:in|into|over|back|through|up)|coming\s+(?:in|into|over|back|through)"
    r"|arriv(?:e|es|ed|ing)|appear(?:s|ed|ing)?|enter(?:s|ed|ing)?|join(?:s|ed|ing)?|step(?:s|ped|ping)?\s+(?:in|into|through)|wander(?:s|ed|ing)?\s+(?:in|into|over|back)"
    r"|slip(?:s|ped|ping)?\s+(?:in|into)|(?:pile|file|troop|crowd|burst|hurr(?:y|ie))(?:s|d|ed|ing)?\s+(?:in|into|through)|show(?:s|ed)?\s+up|turn(?:s|ed)?\s+up|pad(?:s|ded)?\s+in|stroll(?:s|ed)?\s+in|drift(?:s|ed)?\s+in|back\s+from|in\s+the\s+doorway"
    r"|door\s+(?:opens|swings\s+open|creaks)|when\s+you\s+call)\b", re.IGNORECASE)


def _sentences(text: str) -> "list[str]":
    return [x for x in re.split(r"(?<=[.!?])\s+|\n+", text or "") if x.strip()]


def _name_parts(name: str) -> "list[str]":
    low = name.lower()
    return [low] + [p for p in re.split(r"\s+", low) if len(p) >= 3]


def arrival_unvoiced(text: str, name: str, asleep: bool = False) -> bool:
    """True when no sentence names `name` with an arrival cue in it or in the next sentence (an arrival is often "Alpha is back. She drops onto the couch."). Asleep: named at all is enough."""
    parts = _name_parts(name)
    sents = _sentences(text)
    for i, sent in enumerate(sents):
        if not any(p in sent.lower() for p in parts):
            continue
        if asleep:
            return False
        near = sent + " " + (sents[i + 1] if i + 1 < len(sents) else "")
        if _ARRIVAL_CUE_RE.search(near):
            return False
    return True


def missed_items(text: str, items: "list[dict]") -> "list[dict]":
    """The must-voice items `text` leaves out. A group (same `groupId`) is voiced when any member is."""
    from routes.chat_helpers import _exit_unvoiced

    def unvoiced(it: dict) -> bool:
        if it.get("kind") == "departure":
            return _exit_unvoiced(text, {"name": it["name"], "to": ""})
        return arrival_unvoiced(text, it["name"], asleep=it.get("asleep") is True)

    voiced_groups = {it.get("groupId") for it in items if it.get("groupId") and not unvoiced(it)}
    return [it for it in items if not (it.get("groupId") and it.get("groupId") in voiced_groups) and unvoiced(it)]


def must_voice_hits(text: str, snap: dict, ctx):
    from src import world_first_turn
    items = world_first_turn.must_voice_items(ctx.owner)
    if not items or not (text or "").strip():
        return []
    out, seen_groups = [], set()
    for it in missed_items(text, items):
        g = it.get("groupId")
        if g and g in seen_groups:
            continue  # a group is one clause: one line in the note
        if g:
            seen_groups.add(g)
        out.append(one_check.Hit(0, (0, 0), "", key=("arrived" if it.get("kind") == "arrival" else "left"), subject=it["name"], source=("worldBlockItems",)))
    return out


def register() -> None:
    one_check.register_rule(RULE, "must-voice", must_voice_hits, mode=one_check.MODE_ONCE)
