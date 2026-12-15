"""ORW-1300: what TODAY'S live movement gates would commit for a test-set message, scored like a reading so the two can be compared. RUN-ONLY: the test-set runner's `baseline` word is its one caller.

Covers what code or the act-first call commits today: move, bed, search, call-over and advance. Pledges and pitches are recorded by the narrator model during its reply, which this cannot replay, so they are never
proposed here and the comparison is made on the movement kinds only. Waits are not measured."""
from __future__ import annotations

from typing import Any, Awaitable, Callable

MOVEMENT_KINDS = frozenset({"move", "search", "call-over", "bed", "claim-bed", "advance"})


def _p(kind: str, ids=(), room=None) -> dict:
    return {"kind": kind, "targets": {"ids": list(ids), "room": room}, "words": "", "pressed": []}


async def read(text: str, *, call: Callable[..., Awaitable[list]], names: list, rooms: list, here: str, fence: str, **call_kwargs) -> dict:
    """{"proposals", "outcome"} for one message, through today's own functions. The set carries no game state, so the house is assumed open: nothing pending, the next step offered, sleep offered to the model round."""
    from src import act_first as af, summon_call

    t = text.replace("Role ", "")  # the gates match a houseguest by first name
    roster = {f"npc:{i + 1}": n for i, n in enumerate(names)}
    by_name = {n: k for k, n in roster.items()}
    ctx: dict = {"pending_kind": None, "required_lever": "advanceGame", "social_hold": False, "room_names": None, "here": here, "people": list(names), "roster": roster, "rooms": list(rooms),
                 "recent_ids": [], "addressee": None, "sleep_ok": True}  # ORW-1650: the bed word gate is gone; the baseline is the act-first model round with sleep offered (the set carries no board)
    props: list = []
    escort = af.escort_intent(t, ctx)
    if escort:
        props.append(_p("call-over", [escort["id"]], escort.get("room")))
    else:
        private = af.private_talk_intent(t, ctx)
        if private and private.get("id"):
            props.append(_p("call-over", [private["id"]], private.get("room")))
    d = await af.decide(t, rooms, ctx=ctx, fence=fence, call=call, **call_kwargs)
    for tool, args in d["acts"]:
        if tool == "moveTo":
            props.append(_p("move", room=args.get("room")))
        elif tool == "claimBed":  # ORW-1651
            props.append(_p("claim-bed", room=args.get("room")))
        elif tool == "turnIn":
            props.append(_p("bed", room=args.get("room")))
        elif tool == "search":
            props.append(_p("search", [by_name[args["who"]]] if args.get("who") in by_name else []))
        elif tool == "followInvite":
            props.append(_p("move", room=args.get("room")))
        elif tool == "advance" and args.get("lever") == "advanceGame":
            props.append(_p("advance"))
    if not any(p["kind"] == "call-over" for p in props):
        called = summon_call.called_in_other_room(t, [{"id": k, "name": n} for k, n in roster.items()])
        if called:
            props.append(_p("call-over", [called]))
    return {"proposals": props, "outcome": "read" if d["outcome"].split(":")[0] not in ("error", "timeout") else f"fallback:{d['outcome']}"}
