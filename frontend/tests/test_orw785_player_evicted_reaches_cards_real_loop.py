"""ORW-785: the voted-out PLAYER's night, through the REAL loop (real engine bundle + real FE chat route + a scripted narrator that calls NO tools, i.e. the narrator voices every goodbye in one
reply and the engine still owes its goodbye beats). Nothing is set by hand: the season is walked by the FE's own sanctioned door + real chat turns. The FE belt (`drain_player_eviction_to_card`,
bounded by EVICTED_PLAYER_DRAIN_MAX_ADVANCES) must keep advancing until the exit-interview card is up; after the player answers it, the next typed turn must reach the spectator-choice card.
Roles only. Needs the built engine bundle (skips cleanly without it)."""
from __future__ import annotations

import pytest

from test_m0_3_midgen_join import _stack  # noqa: F401  (the shared real-stack fixture)
from _a64_walk import _walk_week_one, _path, _fresh, _session, _start_day, _send, _engine

pytestmark = pytest.mark.browser

# Seasons are walked in this order (a restart on the same stack carries earlier seasons' names, which shifts later seeds); the first whose NPC HOH puts the player on the block AND evicts them is used.
# ORW-480 (ORW-1198 way): the precondition is BUILT, not hunted by seed. Before week one's nominations the player betrays every houseguest on record (the player channel's own
# recordInteraction, kind "betrayal": the engine folds its own trust/threat impact), so an NPC HOH puts the player on the block and the house votes them out. A seed only decides who wins HOH
# (a player HOH is never on the block), so the walk takes the first season in order where that happened; the old pinned list (5, 18, 10, ...) moved whenever the cast or a gameplay rule did.
SEEDS = tuple(range(1, 9))
BETRAYALS = 3  # rounds of a betrayal scene toward every living houseguest


def _turn_the_house(stack, seed):
    """The built precondition: the player betrays every living houseguest on record, BETRAYALS times (the engine decides what that costs them)."""
    st = _engine(stack, "getGameState")
    others = [h["id"] for h in st.get("house") or [] if h.get("status") in (None, "active") and h.get("id") != "player"]
    for r in range(BETRAYALS):
        _engine(stack, "recordInteraction", {"initiator": "player", "witnessSet": ["player"], "toward": others, "kind": "betrayal",
                                              "content": "The player tells the house they will cut every one of them the first chance they get.", "idempotencyKey": f"orw785-turn-{seed}-{r}"})


def _board(stack):
    st = _engine(stack, "getGameState")
    return (st.get("eviction") or {}).get("stage"), (st.get("pending") or {}).get("kind")


def test_a_voted_out_player_reaches_the_exit_interview_then_spectator_choice(_stack):  # noqa: F811
    sid = None
    for seed in SEEDS:
        _fresh(_stack, seed)
        sid = _session(_stack, f"orw785-{seed}")
        _start_day(_stack, sid)
        _turn_the_house(_stack, seed)
        if _path(_walk_week_one(_stack, sid, want="block")) == "evicted":
            break
    else:
        pytest.fail(f"none of the seeds {SEEDS} voted the player out in week 1 - re-pick")
    # The walk's own turns already ran the belt; the card must be up while the engine is still in the eviction (not yet rolled on).
    stage, kind = _board(_stack)
    if kind != "exit-interview":  # one more typed turn is allowed to bring it (the player types on)
        _send(_stack, sid, "I type on after the goodbyes.", "orw785-typed-1")
        stage, kind = _board(_stack)
    assert (stage, kind) == ("exit-interview", "exit-interview"), f"the exit-interview card never appeared: stage={stage} pending={kind}"
    st = _engine(_stack, "getGameState")
    _engine(_stack, "submitDecision", {"kind": "exit-interview", "vote": st["pending"]["stances"][0]})
    for i in range(3):  # the player types on; the belt owes the result stage, which raises the watch-or-skip card
        _send(_stack, sid, f"Still typing {i}.", f"orw785-typed-b{i}")
        if _board(_stack)[1] == "spectator-choice":
            break
    assert _board(_stack)[1] == "spectator-choice", f"the spectator-choice card never appeared: {_board(_stack)}"
