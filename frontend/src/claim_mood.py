"""ORW-1531: when a sentence carries the words of a game claim without stating it. One small set of tests of MEANING, shared by the screens that read board claims:

- the predicate is denied ("has not been evicted", "you haven't met everyone");
- the sentence asks it ("Has Alpha really been evicted?");
- the verb has another object than the game's ("evicted from the comfy chair", "nominated for best snorer").

PURE: no I/O. `start` and `end` are the claim match's offsets in `sentence`."""
from __future__ import annotations

import re

# the negator governs the verb at `start`: only auxiliaries and adverbs may stand between them ("not only did X win" is not matched)
_DENIED_RE = re.compile(r"(?:\bnot|\bnever|n['’]t)(?:\s+(?:yet|actually|officially|even|really|quite|be|been|being|get|got|gotten))*\s*$", re.IGNORECASE)
# an inverted question: it opens with the auxiliary and ends on "?" ("You won HOH, can you believe it?" opens with its subject, so it stays a claim)
_ASKED_RE = re.compile(r"^\W*(?:has|have|had|is|are|am|was|were|did|do|does|can|could|will|would|should)\b[^.!\n]*\?[\"”'’)\s]*$", re.IGNORECASE)
# the eviction is from the house or the game; the nomination is for eviction. Anything else is a joke or another sense of the word.
_OTHER_OBJECT_RE = re.compile(r"\bevicted\s+from\s+(?!(?:(?:the|this|our)\s+)?(?:big\s+brother|house\b|game\b))\w"
                              r"|\bnominated\s+for\s+(?!(?:(?:the\s+)?(?:eviction|block)\b))\w", re.IGNORECASE)


def not_a_claim(sentence: str, start: int, end: int) -> bool:
    """True when the match at `start:end` does not state its outcome."""
    if _DENIED_RE.search(sentence[:start]) or _ASKED_RE.search(sentence):
        return True
    return any(m.start() < end and m.end() > start for m in _OTHER_OBJECT_RE.finditer(sentence))
