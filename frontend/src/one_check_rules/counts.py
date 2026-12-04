"""One check, slice S7 (ORW-1249, TC-4.1 counts): a stated headcount the engine contradicts ("ten of the cast in the house now" with twelve inside; "the kitchen is empty" with three people
in it). The rule CALLS the headcount wall (`chat_helpers.screen_headcount_wall`) on the whole reply in report mode, handing it the check's one snapshot: its `premiere.entrance` and
`whereabouts.counts` stand in for the wall's two reads, so nothing is read, dropped, ledgered or re-grounded.

COUNT mode. While it counts, the guard keeps dropping the sentence exactly as before; once promoted to a finding, the headcount wall is not run on the draft or the rewrite and the check judges the
count instead (`outcome.defers_to_check`)."""
from __future__ import annotations

from src import one_check

RULE = "headcount-wall"


async def count_hits(text, snap, ctx):
    from routes import chat_helpers as ch
    if not isinstance(snap, dict):
        return []
    seen: list = []
    await ch.screen_headcount_wall(ctx.owner, text, state_in=snap, report=seen)
    return [one_check.Hit(i, (at, at + len(part)), part.strip(), key="present_count", source=("whereabouts", "premiere")) for i, (at, part, _kind) in enumerate(seen, 1)]


def register() -> None:
    one_check.register_rule(RULE, "count", count_hits, mode=one_check.MODE_COUNT)
