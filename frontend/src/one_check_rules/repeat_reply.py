"""ORW-1765: a whole reply that is word for word one of the narrator's earlier replies in the same save (after whitespace and markup are normalized) is a rule of the one check, fact kind
`repeat`, FINDING mode. A live finale sent the same reply on 11 of 16 consecutive turns, each a fresh model call, and nothing cut it. It is held to the same path as any failed reply: one
rewrite that names the repeat and points at this turn's new beat, re-checked (a rewrite that repeats again is a finding again), else the plain line.

Narrow by design: the WHOLE normalized reply must equal the WHOLE normalized earlier reply, and a reply under MIN_CHARS normalized characters (an acknowledgement, a card prompt) is never judged. A
repeated sentence or line inside a longer reply is the business of the other repeat guards. The history is every narrator reply saved this season, as digests (`ctx.prior_digests`, derived from the stored rows each turn, so a restart needs no second store), plus `ctx.prior_replies` (the prompt's last few); no history, no hit."""
from __future__ import annotations

import hashlib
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


def reply_digest(text):
    """A short digest of the normalized reply, or None for a reply under MIN_CHARS (never judged, so never kept)."""
    norm = normalize(text if isinstance(text, str) else "")
    return hashlib.sha1(norm.encode("utf-8")).hexdigest() if len(norm) >= MIN_CHARS else None


def repeat_reply_hits(text, snap, ctx):
    t = text or ""
    d = reply_digest(t)
    if d is None:
        return []
    seen = getattr(ctx, "prior_digests", ()) or ()
    if d in seen or any(reply_digest(str(p)) == d for p in getattr(ctx, "prior_replies", ()) or ()):
        span = (0, len(t))
        return [one_check.Hit(1, span, " ".join(t.split())[:80], source=())]
    return []


def register() -> None:
    one_check.register_rule(RULE, "repeat", repeat_reply_hits, mode=one_check.MODE_FINDING)
