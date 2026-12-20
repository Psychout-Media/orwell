"""ORW-1765: a whole reply that is word for word one of the narrator's last replies in the same conversation (after whitespace and markup are normalized) is a rule of the one check, fact kind
`repeat`, FINDING mode. A live finale sent the same reply on 11 of 16 consecutive turns, each a fresh model call, and nothing cut it. It is held to the same path as any failed reply: one
rewrite that names the repeat and points at this turn's new beat, re-checked (a rewrite that repeats again is a finding again), else the plain line.

Narrow by design: the WHOLE normalized reply must equal the WHOLE normalized earlier reply, and a reply under MIN_CHARS normalized characters (an acknowledgement, a card prompt) is never judged. A
repeated sentence or line inside a longer reply is the business of the other repeat guards. The history is `ctx.prior_replies` (set by the turn run from the conversation); no history, no hit."""
from __future__ import annotations

import re

from src import one_check

RULE = "repeat-reply"
MIN_CHARS = 40

_MARKUP = re.compile(r"[*_`#>~|\\]+")
_MENTION = re.compile(r"@\[([^\]]*)\]")


def normalize(text: str) -> str:
    """The reply with markup and whitespace folded away: the form two replies are compared in."""
    t = _MENTION.sub(r"\1", text or "")
    t = _MARKUP.sub(" ", t)
    return " ".join(t.casefold().split())


def repeat_reply_hits(text, snap, ctx):
    t = text or ""
    norm = normalize(t)
    if len(norm) < MIN_CHARS:
        return []
    for prior in getattr(ctx, "prior_replies", ()) or ():
        if normalize(str(prior)) == norm:
            span = (0, len(t))
            return [one_check.Hit(1, span, " ".join(t.split())[:80], source=())]
    return []


def register() -> None:
    one_check.register_rule(RULE, "repeat", repeat_reply_hits, mode=one_check.MODE_FINDING)
