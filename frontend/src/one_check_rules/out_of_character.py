"""One check, slice S12 (ORW-1249): the out-of-character screens as rules of the one check. COUNT mode, fact kind `out-of-character` (content-free correction).

- `fourth-wall`: the reply's opening sentence names the game as a scene, script or take (`fourth_wall_guard.fourth_wall_sentences`, game rule).
- `refusal`: the reply's opening sentence refuses the request in the model's own voice (`refusal_guard.refusal_sentences`, game rule).

Both judge the whole draft as one reply: the opening sentence is the draft's first, and no quote is open before it. They read no state. The stream's cuts (`_strip_fourth_wall`,
`_withhold_leading_refusal`) are unchanged until S13 (ORW-1306)."""
from __future__ import annotations

from src import one_check

FOURTH_WALL = "fourth-wall"
REFUSAL = "refusal"
RULES = (FOURTH_WALL, REFUSAL)


def _hits(text, sentences):
    out, start = [], 0
    for n, sent in enumerate(sentences or (), 1):
        sent = (sent or "").strip()
        at = text.find(sent, start) if sent else -1
        if at < 0:
            continue
        start = at + len(sent)
        out.append(one_check.Hit(n, (at, at + len(sent)), sent, source=()))
    return out


def fourth_wall_hits(text, snap, ctx):
    from src import fourth_wall_guard as fw
    return _hits(text or "", fw.fourth_wall_sentences(text or "", True, False, True)) if (text or "").strip() else []


def refusal_hits(text, snap, ctx):
    from src import refusal_guard as rg
    return _hits(text or "", rg.refusal_sentences(text or "", True, False, True)) if (text or "").strip() else []


def register() -> None:
    one_check.register_rule(FOURTH_WALL, "out-of-character", fourth_wall_hits, mode=one_check.MODE_COUNT)
    one_check.register_rule(REFUSAL, "out-of-character", refusal_hits, mode=one_check.MODE_COUNT)
