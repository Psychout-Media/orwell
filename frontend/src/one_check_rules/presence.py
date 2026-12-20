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
        _sf = one_check.snapshot_facts(snap)
        here = set(_sf.get("present") or ())
        far = set(_sf.get("out_of_earshot") or ())  # ORW-1737: in the room but out of earshot: the finding is about their words, so they stay the subject
    except Exception:  # failsoft-ok: the subject stays as it was
        here, far = set(), set()
    try:   # ORW-1737: counts and booleans only, never a name: why a finding's subject is what it is (read from the kit's fe.log)
        import logging
        for _pos, _sent, _who, _i in seen:
            logging.getLogger(__name__).info("[one-check-diag] presence subject: in_here=%s in_far=%s here=%d far=%d", _who in here, _who in far, len(here), len(far))
    except Exception:  # failsoft-ok: a diagnostic line never changes the reply
        pass
    for pos, sent, who, i in seen:
        if sent.strip():
            out.append(one_check.Hit(i, (pos, pos + len(sent)), sent.strip(), key="present", subject="" if (who in here and who not in far) else (who or ""), source=("whereabouts", "house")))
    return out


def register() -> None:
    one_check.register_rule(RULE, "presence", presence_hits, mode=one_check.MODE_COUNT)  # count until promoted: the streaming presence wall keeps acting
