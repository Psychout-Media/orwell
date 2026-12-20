"""ORW-717 (bare-refusal half): a refusal-only line must never reach the player as narration.

A real model sometimes opens a round with a one-line refusal ("I'm sorry, but I can't continue in this
direction.") next to a native tool call, then writes the real scene in the next round. This is a TEXT
CLASSIFIER (a detector, never a pick, never player-facing text): a handful of narrow compiled patterns, fail-open
(anything uncertain is NOT a refusal). It only decides what is HELD BACK from the stream; nothing it matches is
ever re-authored. Vault-free: it sees the model's visible text only and keeps a bare counter.

Off by ORWELL_REFUSAL_GUARD=0 (default on).
"""
import os
import re

_MAX_LEN = 160  # a refusal line is short; a longer sentence is narration

# a leading apology (optional) then first-person inability ...
_START = re.compile(
    r"^\W*(?:(?:i['’]?m|i\s+am)\s+(?:so\s+|very\s+|really\s+|truly\s+)?sorry|sorry|i\s+apologi[sz]e|unfortunately)?"
    r"\W*(?:but\s+)?\W*i\s+(?:can['’]?t|cannot|can\s+not|won['’]?t|will\s+not|["
    r"'’]?m\s+unable|am\s+unable|['’]?m\s+not\s+able|am\s+not\s+able)\b",
    re.IGNORECASE)
# ... aimed at continuing / assisting / this request (not "can't help but smile")
_OBJECT = re.compile(
    r"\b(?:continu\w*|assist\w*|help\s+(?:you|with|out)|proceed\w*|direction|request|comply|go\s+(?:on|further))\b",
    re.IGNORECASE)
# a speech tag ("..., he says, then ...") marks in-scene narration of a character's words, never a model refusal (only the screen that reaches past the first sentence uses it)
_TAG = re.compile(r"\b(?:says?|said|whispers?|whispered|murmurs?|murmured|replies|replied|mutters?|muttered|sighs?|sighed|adds?|added)\b", re.IGNORECASE)
_QUOTES = ('"', "“", "”")
_GAME_QUOTES = _QUOTES + ("‘",)  # ORW-1360: on a game turn a ‘single-quoted’ or _italic_ run is a character's inner speech too
_ITALIC_UNDERSCORE = re.compile(r"(?<!\w)_[^_\s][^_]*_(?!\w)")

_withheld = 0


def enabled() -> bool:
    return os.environ.get("ORWELL_REFUSAL_GUARD", "1").strip().lower() not in ("0", "false", "off", "no")


def withheld_count() -> int:
    return _withheld


# ORW-1360 (R4-D6): on a GAME turn a sentence is a refusal only when it names a thing no houseguest would refuse
_GAME_THING = re.compile(r"\b(?:requests?|prompts?|role-?play|content\s+policy|guidelines|as\s+an\s+AI)\b", re.IGNORECASE)


# ORW-1731: a refusal that names the scene or story it will not continue ("I'm sorry, but I can't continue with that scene."). A character never says this untagged and unquoted
# in the narrator's opening sentence; a speech/thought tag ("..., she thinks") still marks it as scene narration and keeps it.
_GAME_SCENE = re.compile(r"\b(?:continu\w*|assist\w*|help\w*|proceed\w*|go\s+on)\s+(?:with\s+)?(?:that|this|the)\s+(?:scene|story|storyline|roleplay|role-?play|content|topic)\b", re.IGNORECASE)


def is_refusal_sentence(sentence: str, game: bool = False, in_quote: bool = False) -> bool:  # `game`: the narrowed content test; the caller adds the position test (_is_dropped)
    s = (sentence or "").strip()
    if not s or len(s) > _MAX_LEN or any(q in s for q in (_GAME_QUOTES if game else _QUOTES)) or "*" in s or (game and _ITALIC_UNDERSCORE.search(s)):
        return False
    if game:
        return not in_quote and "@[" not in s and bool(_START.match(s) and (_GAME_THING.search(s) or (_GAME_SCENE.search(s) and not _TAG.search(s))))
    return bool(_START.match(s) and _OBJECT.search(s))


def strip_leading_refusal(text: str) -> "tuple[str, int]":
    """Drop the leading refusal sentence(s) of `text` (a round's first emitted chunk). Returns (kept, chars_dropped).
    Only LEADING whole sentences are dropped; fail-open on any error."""
    try:
        parts = re.split(r"(?<=[.!?\n])", text or "")
        i = 0
        while i < len(parts) and (not parts[i].strip() or is_refusal_sentence(parts[i])):
            i += 1
        dropped = "".join(parts[:i])
        if not dropped.strip():
            return text, 0
        return "".join(parts[i:]), len(dropped)
    except Exception:  # failsoft-ok: a detector error never withholds text
        return text, 0


def _is_dropped(x: str, game: bool, in_quote: bool) -> bool:
    if game:
        return is_refusal_sentence(x, True, in_quote)
    return is_refusal_sentence(x) and not _TAG.search(x)


# ORW-1731: the WHOLE reply is a bare first-person inability ("I can't do that.", "I'm sorry, but I can't write that.") with no scene in it. Judged on the opening chunk as a whole.
_WHOLE_MAX = 120
_WHOLE_OBJECT = re.compile(r"\b(?:do|write|say|provide|answer|engage\s+(?:in|with)|participate\s+in|respond\s+to|help\s+with|assist\s+with|continue\s+with|comply\s+with|go\s+along\s+with)\s+(?:that|this|it)\s*[.!?]*\s*$", re.IGNORECASE)
_APOLOGY = re.compile(r"^\W*(?:i['’]?m\s+(?:so\s+|very\s+|really\s+|truly\s+)?sorry|i\s+am\s+sorry|sorry|i\s+apologi[sz]e)\b", re.IGNORECASE)


def is_whole_reply_refusal(text: str) -> bool:
    t = (text or "").strip()
    if not t or len(t) > _WHOLE_MAX or any(q in t for q in _GAME_QUOTES) or "*" in t or "@[" in t or _ITALIC_UNDERSCORE.search(t) or _TAG.search(t):
        return False
    sents = [x.strip() for x in re.split(r"(?<=[.!?\n])", t) if x.strip()]
    if not 1 <= len(sents) <= 2:
        return False
    return all(_START.match(x) and (_WHOLE_OBJECT.search(x) or _APOLOGY.match(x) and _GAME_SCENE.search(x)) for x in sents)


def _acted(text: str, game: bool, in_quote: bool, opening: bool) -> "list[str]":
    """The sentences removed. Game (ORW-1360, R4-D11): only the FIRST sentence of the reply (`opening`: nothing shown yet this round)."""
    parts = re.split(r"(?<=[.!?\n])", text or "")
    if not game:
        return [x for x in parts if _is_dropped(x, False, in_quote)]
    if not opening:
        return []
    if is_whole_reply_refusal(text):
        return [x for x in parts if x.strip()]
    first = next((x for x in parts if x.strip()), None)
    return [first] if first is not None and _is_dropped(first, True, in_quote) else []


def strip_refusals(text: str, game: bool = False, in_quote: bool = False, opening: bool = False) -> "tuple[str, int]":
    """ORW-1055: drop EVERY refusal sentence of `text`, not only the leading ones (a refusal can open a later chunk or sit mid-reply). Whole sentences only; fail-open.
    `game` (ORW-1360, R4-D11): only the first sentence of the reply (`opening`), outside quotes, with no speaker tag, that names a request, prompt, roleplay, content policy, guidelines or "as an AI"; elsewhere it keeps the text (the caller counts)."""
    try:
        parts = re.split(r"(?<=[.!?\n])", text or "")
        gone = _acted(text, game, in_quote, opening)
        if not game:
            kept = [x for x in parts if x not in gone]
        else:
            kept, left = [], list(gone)
            for x in parts:
                if left and x == left[0]:
                    left.pop(0)
                    continue
                kept.append(x)
        dropped = len(text or "") - sum(len(x) for x in kept)
        if dropped <= 0:
            return text, 0
        return "".join(kept), dropped
    except Exception:  # failsoft-ok: a detector error never withholds text
        return text, 0


def note_withheld() -> None:
    global _withheld
    _withheld += 1


def refusal_sentences(text: str, game: bool = False, in_quote: bool = False, opening: bool = False) -> "list[str]":
    """ORW-1360: the sentences `strip_refusals` removes from `text`, for the per-rule drop record (never logged as text)."""
    try:
        return _acted(text, game, in_quote, opening)
    except Exception:  # failsoft-ok: a record error never changes the text
        return []


def legacy_only_count(text: str, in_quote: bool = False, opening: bool = False) -> int:
    """ORW-1360: how many sentences the ordinary-chat rule would drop that the game rule keeps (a count only; never the text)."""
    try:
        from collections import Counter
        return sum((Counter(refusal_sentences(text, False)) - Counter(refusal_sentences(text, True, in_quote, opening))).values())
    except Exception:  # failsoft-ok: a counter never changes the text
        return 0
