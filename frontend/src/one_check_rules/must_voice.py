"""World first, slice S10 (ORW-1285 / TC-2.8, TC-2.9 rule): the world block's must-voice items are checked before display. Each arrival and departure the block told the narrator to voice
must be shown in the reply; one that is left out enters the one check's rewrite (mode `once`: the first check only, so a second miss leaves the reply as it is; a missed departure is then re-grounded
into the next turn by the exit check, ORW-1160). A departure uses the exit check's own predicate (`chat_helpers._exit_unvoiced`); an arrival is voiced when a sentence names the houseguest with an arrival cue (or the next sentence
carries the cue); someone who arrived asleep is voiced when named at all. Items moving as a group count as voiced when any one of them is. No block this turn, no items, no hits.
ORW-1286 (R2-3): after a crown the block also hands over the new HOH's room opened to the house and the photos and letter (must voice; a snub or a slip is detail, never checked) and, while
the room stays open, a sentence that calls it shut, locked or empty is a finding. Same mode once: one rewrite, never the plain line."""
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


_WOKE_CUE_RE = re.compile(r"\b(?:wak(?:es|ing|ed)|woke|stir(?:s|red|ring)?|sits?\s+up|sat\s+up|yawn\w*|stretch(?:es|ed|ing)?|(?:eyes?\s+(?:open|blink)\w*)|opens?\s+(?:an?\s+|one\s+|their\s+|his\s+|her\s+)?eyes?|(?:is|are)\s+(?:up|awake))\b", re.IGNORECASE)
_SLEPT_CUE_RE = re.compile(r"\b(?:asleep|sleep(?:s|ing)?|slept|snor\w+|doz\w+|nod(?:s|ded|ding)?\s+off|drift(?:s|ed|ing)?\s+off|out\s+cold|eyes?\s+(?:close|shut|slide\s+shut)\w*|passes?\s+out|passed\s+out)\b", re.IGNORECASE)


def sleep_change_unvoiced(text: str, name: str, woke: bool) -> bool:
    """ORW-1273 (TC-0.14): True when no sentence names `name` with a waking (or sleeping) cue in it or in the next sentence."""
    cue = _WOKE_CUE_RE if woke else _SLEPT_CUE_RE
    parts = _name_parts(name)
    sents = _sentences(text)
    return not any(any(p in sent.lower() for p in parts) and cue.search(sent + " " + (sents[i + 1] if i + 1 < len(sents) else "")) for i, sent in enumerate(sents))


def missed_items(text: str, items: "list[dict]") -> "list[dict]":
    """The must-voice items `text` leaves out. A group (same `groupId`) is voiced when any member is."""
    from routes.chat_helpers import _exit_unvoiced

    def unvoiced(it: dict) -> bool:
        if it.get("kind") == "departure":
            return _exit_unvoiced(text, {"name": it["name"], "to": ""})
        return arrival_unvoiced(text, it["name"], asleep=it.get("asleep") is True)

    voiced_groups = {it.get("groupId") for it in items if it.get("groupId") and not unvoiced(it)}
    return [it for it in items if not (it.get("groupId") and it.get("groupId") in voiced_groups) and unvoiced(it)]


# ---- ORW-1286 (R2-3): the crown's HOH room -------------------------------------------------------------------------------------------------------------------------------------
_HOH_REF = r"(?:\bthe\s+hoh\b|\bhead\s+of\s+household\b|\bnew\s+hoh\b)"
_ROOM_CUE_RE = re.compile(r"\b(?:room|suite|upstairs|up\s+the\s+stairs|up\s+to|stairs|door\s+(?:opens|swings)|reveal\w*)\b", re.IGNORECASE)
_LETTER_CUE_RE = re.compile(r"\b(?:letters?|photos?|photographs?|pictures?\s+from\s+home|note\s+from\s+home)\b", re.IGNORECASE)
_SHUT_RE = re.compile(r"\b(?:shut|locked|closed|sealed|empty|deserted|off[\s-]+limits|nobody|no[\s-]+one|no\s+one)\b", re.IGNORECASE)
_NEG_BEFORE_RE = re.compile(r"(?:\bnot|\bnever|n't|\bno\s+longer|\bisn't|\baren't|\bwasn't|\bhardly)\b[^.!?]{0,20}$", re.IGNORECASE)


def _hoh_tokens(hoh: str) -> "list[str]":
    """The HOH's full name and each part of it at ANY length (matched on word boundaries, so a short name such as "Bo" is safe)."""
    low = hoh.strip().lower()
    return [low] + [p for p in re.split(r"\s+", low) if p and p != low]


def _hoh_ref_re(hoh: str) -> "re.Pattern[str]":
    parts = [re.escape(p) for p in _hoh_tokens(hoh)]
    return re.compile(r"(?<![\w'’])(?:" + "|".join(parts) + r")(?![\w])|" + _HOH_REF, re.IGNORECASE)


def hoh_open_unvoiced(text: str, hoh: str) -> bool:
    """True when no sentence names the new HOH (or "the HOH") with a room cue in it or the next sentence ("Everyone piles up the stairs to Alpha's room.")."""
    ref = _hoh_ref_re(hoh)
    sents = _sentences(text)
    for i, sent in enumerate(sents):
        if ref.search(sent) and _ROOM_CUE_RE.search(sent + " " + (sents[i + 1] if i + 1 < len(sents) else "")):
            return False
    return True


def hoh_letter_unvoiced(text: str) -> bool:
    """True when the reply never shows the photos or the letter from home."""
    return not _LETTER_CUE_RE.search(text or "")


def hoh_room_shut_claims(text: str, hoh: str) -> "list[tuple[int, int, int, str]]":
    """(sentence_no, start, end, sentence) of each sentence that calls the open HOH room shut, locked or empty (not negated: "the HOH room isn't locked" is fine)."""
    from src import predisplay_check as pd
    first = r"|".join(re.escape(p) for p in _hoh_tokens(hoh) if " " not in p)
    room = re.compile(r"(?:\bhoh\s+(?:room|suite)\b|\bhead\s+of\s+household(?:['’]s)?\s+(?:room|suite)\b" + (r"|\b(?:" + first + r")['’]s\s+(?:hoh\s+)?(?:room|suite)\b" if first else "") + r")", re.IGNORECASE)
    out, off = [], 0
    for i, part in enumerate(pd._parts(text), 1):
        if room.search(part):
            for m in _SHUT_RE.finditer(part):
                if not _NEG_BEFORE_RE.search(part[:m.start()]):
                    out.append((i, off, off + len(part), part))
                    break
        off += len(part)
    return out


def _hoh_room_hits(text: str, owner) -> list:
    from src import world_first_turn
    hr = world_first_turn.hoh_room_items(owner)
    if not hr:
        return []
    out = []
    if "open" in hr["mustVoice"] and hoh_open_unvoiced(text, hr["hoh"]):
        out.append(one_check.Hit(0, (0, 0), "", key="hoh_room_opened", subject=hr["hoh"], source=("worldBlockItems",)))
    if "letter" in hr["mustVoice"] and hoh_letter_unvoiced(text):
        out.append(one_check.Hit(0, (0, 0), "", key="hoh_letter", subject=hr["hoh"], source=("worldBlockItems",)))
    if hr["open"]:
        for n, a, b, sent in hoh_room_shut_claims(text, hr["hoh"]):
            if a < b:
                out.append(one_check.Hit(n, (a, b), sent.strip(), key="hoh_room_open", subject=hr["hoh"], source=("worldBlockItems",)))
    return out


def _fold(s: str) -> str:
    """Lower-cased words only: quotes, dashes and punctuation dropped, spaces collapsed, so a quoted echo matches however it is punctuated."""
    return " ".join(re.sub(r"[^\w\s]", " ", (s or "").replace("\u2019", "'").replace("'", ""), flags=re.UNICODE).lower().split())


def heard_words_unvoiced(text: str, words: str) -> bool:
    """ORW-1664: True when the reply never carries the player's own words, word for word (the holder was told never to change them)."""
    w = _fold(words)
    return bool(w) and w not in _fold(text)


def _heard_words_hits(text: str, owner) -> list:
    from src import world_first_turn
    hw = world_first_turn.heard_words_item(owner)
    if hw and heard_words_unvoiced(text, hw["words"]):
        return [one_check.Hit(0, (0, 0), "", key="heard_words", subject=hw["name"], source=("worldBlockItems",))]
    return []


def must_voice_hits(text: str, snap: dict, ctx):
    from src import world_first_turn
    if not (text or "").strip():
        return []
    out = _hoh_room_hits(text, ctx.owner) + _heard_words_hits(text, ctx.owner)
    items = world_first_turn.must_voice_items(ctx.owner)
    if not items:
        return out
    seen_groups = set()
    for it in missed_items(text, items):
        g = it.get("groupId")
        if g and g in seen_groups:
            continue  # a group is one clause: one line in the note
        if g:
            seen_groups.add(g)
        out.append(one_check.Hit(0, (0, 0), "", key=("arrived" if it.get("kind") == "arrival" else "left"), subject=it["name"], source=("worldBlockItems",)))
    return out


def register() -> None:
    one_check.register_rule(RULE, "must-voice", must_voice_hits, mode=one_check.MODE_COUNT)  # count until measured; its promoted mode is `once`
