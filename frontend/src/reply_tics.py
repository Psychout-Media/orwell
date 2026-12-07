"""ORW-1032 (a): how often the narrator's shown replies reuse the same short phrases ("says it flat", "arms crossed"). A deterministic count over the
replies the player already read: no model call, no prompt change, nothing handed to the narrator. Pure and stdlib-only."""
from __future__ import annotations

import re
from typing import Iterable

_WORD = re.compile(r"[a-z']+")
# Words that carry no style of their own: a phrase made only of these ("in the", "and then he") is grammar, not a tic.
_GLUE = frozenset("a an the and or but so then of to in on at by for with from as is was be been are were it its it's he she they them his her their him i you we me my your our this that there here not no just".split())
MIN_REPLIES = 4   # a phrase must turn up in at least this many different replies to be reported
TOP = 12


def _words(text: str) -> list[str]:
    return _WORD.findall((text or "").lower())


def repeated_phrases(replies: Iterable[str], n: int = 3, min_replies: int = MIN_REPLIES, top: int = TOP) -> list[dict]:
    """The most reused ``n``-word phrases: ``[{phrase, replies, share}]``, most replies first. ``replies`` counts each reply once however often it repeats the phrase
    inside it; ``share`` is that over all replies (0..1, 3 places). A phrase of only glue words is skipped."""
    texts = [t for t in replies if isinstance(t, str) and t.strip()]
    if not texts or n < 1:
        return []
    seen: dict[str, int] = {}
    for t in texts:
        w = _words(t)
        for p in {" ".join(w[i:i + n]) for i in range(len(w) - n + 1) if not all(x in _GLUE for x in w[i:i + n])}:
            seen[p] = seen.get(p, 0) + 1
    rows = [(p, c) for p, c in seen.items() if c >= min_replies]
    rows.sort(key=lambda r: (-r[1], r[0]))
    out: list[dict] = []
    for p, c in rows:
        out.append({"phrase": p, "replies": c, "share": round(c / len(texts), 3)})
        if len(out) >= top:
            break
    return out


def tic_report(replies: Iterable[str]) -> dict:
    """The admin-status figure: the reply count and the 3-word and 4-word phrases reused most."""
    texts = [t for t in replies if isinstance(t, str) and t.strip()]
    return {"replies": len(texts), "threeWord": repeated_phrases(texts, 3), "fourWord": repeated_phrases(texts, 4)}
