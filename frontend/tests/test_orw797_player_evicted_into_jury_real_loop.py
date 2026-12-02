"""ORW-797: the voted-out PLAYER's night when it seats them on the JURY, through the real stack (the ORW-785 test covers only the pre-jury night). The weeks before are walked through the
engine's own levers (no chat turns, nothing set by hand); the walk stops when the engine's own vote names the player with the jury already open, and the goodbyes run on typed chat turns. The belt must bring the exit-interview
card; after it the player holds a juror's seat and is NOT offered the pre-jury watch-or-skip card. Roles only. Needs the built engine bundle (skips cleanly without it)."""
from __future__ import annotations

import pytest

from test_m0_3_midgen_join import _stack  # noqa: F401  (the shared real-stack fixture)
from _a64_walk import _decide, _fresh, _roles, _session, _send, _engine

pytestmark = [pytest.mark.browser, pytest.mark.nightly]  # ORW-797: a season walk of about 5 minutes runs in ci-nightly, never on a PR leg

SEEDS = (2, 1)  # probed one per process (12-02): 2 votes the player out with the jury open in about 5 minutes, 1 in about 7, 5 does not; the walk is the cost, a season of engine advances
PRE_JURY_EVICTIONS = 5  # 16 houseguests, a jury of 9, a final 2: the sixth eviction seats the first juror


def _voted_out_with_jury_open(st) -> bool:
    """The engine has already run this week's vote (it runs on the advance that enters the eviction) and it names the player, with PRE_JURY_EVICTIONS houseguests already out before them."""
    ev = st.get("eviction") or {}
    me = (st.get("player") or {}).get("id")
    if not ev or (ev.get("evictee") or {}).get("id") != me:
        return False
    before = {h.get("id") for h in st.get("house") or [] if h.get("status") not in (None, "active")} - {me}
    return len(before) >= PRE_JURY_EVICTIONS


def _walk_to_jury_eviction(stack) -> bool:
    """Engine levers only, week after week, until the engine's own vote evicts the player with the jury already open (True), or this season cannot get there (False)."""
    ticks = 0
    for _ in range(3000):
        st = _engine(stack, "getGameState")
        if _voted_out_with_jury_open(st):
            return True
        r = _roles(st)
        if r["me"] in r["out"] or st.get("finished"):
            return False
        if st.get("pending"):
            _decide(stack, st["pending"])
        elif st.get("timeOfDay") in ("night", "late-night"):
            _engine(stack, "turnIn")
        else:
            before = st.get("phase")
            after = _engine(stack, "advanceGame", {})
            if after.get("held") or (not after.get("event") and not after.get("pending") and _engine(stack, "getGameState").get("phase") == before):
                for _ in range(12):  # an hour of the player's own message ticks
                    ticks += 1
                    _engine(stack, "noteMessage", {"messageId": f"orw797-t{ticks}"})
    return False


@pytest.mark.timeout(1500)  # the real-stack walk to the sixth eviction is about 5 minutes on the runner
def test_a_player_voted_onto_the_jury_gets_the_exit_interview_and_no_spectator_choice(_stack):  # noqa: F811
    for seed in SEEDS:
        _fresh(_stack, seed)
        sid = _session(_stack, f"orw797-{seed}")
        _send(_stack, sid, "I walk into the house.", f"orw797-{seed}-start")
        if _walk_to_jury_eviction(_stack):
            break
    else:
        pytest.fail(f"none of the seeds {SEEDS} voted the player out with the jury open - re-pick")
    for i in range(8):  # the goodbyes and the exit interview on typed turns (the belt owes the card)
        st = _engine(_stack, "getGameState")
        if (st.get("pending") or {}).get("kind") == "exit-interview":
            break
        if st.get("pending"):
            _decide(_stack, st["pending"])
        _send(_stack, sid, f"I wait for the result {i}.", f"orw797-{seed}-v{i}")
    st = _engine(_stack, "getGameState")
    assert (st.get("pending") or {}).get("kind") == "exit-interview", f"the exit-interview card never appeared: {st.get('eviction')} {st.get('pending')}"
    _engine(_stack, "submitDecision", {"kind": "exit-interview", "vote": st["pending"]["stances"][0]})
    for i in range(3):
        _send(_stack, sid, f"Still typing {i}.", f"orw797-after-{i}")
        st = _engine(_stack, "getGameState")
        assert (st.get("pending") or {}).get("kind") != "spectator-choice", "a juror is offered the pre-jury watch-or-skip card"
    assert (st.get("player") or {}).get("status") == "jury", st.get("player")
    assert st.get("juryHouse"), "the juror has a jury house"
