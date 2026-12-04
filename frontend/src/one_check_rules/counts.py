"""One check, slice S7 (ORW-1249, TC-4.1 counts and asides): a stated headcount the engine contradicts ("ten of the cast in the house now" with twelve inside; "the kitchen is empty" with three people
in it). The rule CALLS the headcount wall (`chat_helpers.screen_headcount_wall`) on the whole reply in report mode, handing it the check's one snapshot: its `premiere.entrance` and
`whereabouts.counts` stand in for the wall's two reads, so nothing is read, dropped, ledgered or re-grounded.

COUNT mode. While it counts, the guard keeps dropping the sentence exactly as before; once promoted to a finding, the headcount wall is not run on the draft or the rewrite and the check judges the
count instead (`outcome.defers_to_check`).

`aside-board-claim` (count mode): a sentence inside a ((production aside)) that restates the board wrongly, judged by the aside screen's own predicates against the board built from the snapshot.
Promoted, the aside screen leaves that sentence (and an aside's headcount, once the count rule is promoted) to the check."""
from __future__ import annotations

from src import one_check

RULE = "headcount-wall"
ASIDE = "aside-board-claim"  # a ((production aside)) that restates the board wrongly: "((You're the veto holder.))" when the board says otherwise


async def count_hits(text, snap, ctx):
    from routes import chat_helpers as ch
    if not isinstance(snap, dict):
        return []
    seen: list = []
    await ch.screen_headcount_wall(ctx.owner, text, state_in=snap, report=seen)
    return [one_check.Hit(i, (at, at + len(part)), part.strip(), key="present_count", source=("whereabouts", "premiere")) for i, (at, part, _kind) in enumerate(seen, 1)]


def aside_hits(text, snap, ctx):
    """Each sentence inside a ((production aside)) that makes a board claim the board (built from the check's snapshot, as the scene adapter builds it) contradicts. No board: no hit (count mode;
    the guard's fail-closed drop on an unreadable engine stays until the rule is promoted)."""
    import re
    from routes import chat_helpers as ch
    from src.agent_loop import _ooc_segments
    from src.one_check_rules.scene import live_signature
    live = live_signature(snap)
    if not live:
        return []
    segs, _open = _ooc_segments(text or "", False)
    out, off, n = [], 0, 0
    for seg, is_aside in segs:
        if is_aside:
            at = off
            for p in re.split(r"(?<=[.!?\n])", seg):
                if p.strip() and ch._aside_sentence_makes_board_claim(p) and ch._aside_claim_contradicts_board(p, live):
                    n += 1
                    out.append(one_check.Hit(n, (at, at + len(p)), p.strip(), source=("ceremony", "player")))
                at += len(p)
        off += len(seg)
    return out


def register() -> None:
    one_check.register_rule(RULE, "count", count_hits, mode=one_check.MODE_COUNT)
    one_check.register_rule(ASIDE, "outcome", aside_hits, mode=one_check.MODE_COUNT)
