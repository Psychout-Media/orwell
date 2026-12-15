"""One-check adapter for the presence wall: calls `chat_helpers.screen_presence_wall` in REPORT mode on the WHOLE reply against the check's one snapshot. Nothing is cut, ledgered or queued."""
from __future__ import annotations

from src import one_check

RULE = "presence-wall"


async def presence_hits(text: str, snap: dict, ctx):
    from routes import chat_helpers
    seen: list = []
    await chat_helpers.screen_presence_wall(ctx.owner, text, alt_state=getattr(ctx, "alt_state", None), state=snap, report=seen)
    out = []
    try:   # ORW-1288: a houseguest who IS here written leaving is not "not here": that finding names nobody, so the correction only lists who is in the room
        here = set(one_check.snapshot_facts(snap).get("present") or ())
    except Exception:  # failsoft-ok: the subject stays as it was
        here = set()
    for pos, sent, who, i in seen:
        if sent.strip():
            out.append(one_check.Hit(i, (pos, pos + len(sent)), sent.strip(), key="present", subject="" if who in here else (who or ""), source=("whereabouts", "house")))
    return out


def register() -> None:
    one_check.register_rule(RULE, "presence", presence_hits, mode=one_check.MODE_COUNT)  # count until promoted: the streaming presence wall keeps acting
