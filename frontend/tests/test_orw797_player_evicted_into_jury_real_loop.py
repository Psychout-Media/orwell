"""ORW-797: the voted-out PLAYER's night when it seats them on the JURY, through the real stack (the ORW-785 test covers only the pre-jury night). The weeks before are walked through the
engine's own levers (no chat turns, nothing set by hand); once the player is on the block with the jury open, the eviction runs on typed chat turns. The belt must bring the exit-interview
card; after it the player holds a juror's seat and is NOT offered the pre-jury watch-or-skip card. Roles only. Needs the built engine bundle (skips cleanly without it)."""
from __future__ import annotations

import pytest

from test_m0_3_midgen_join import _stack  # noqa: F401  (the shared real-stack fixture)
from _a64_walk import _decide, _fresh, _roles, _session, _send, _engine

pytestmark = pytest.mark.browser

SEEDS = tuple(range(1, 31))  # the first whose season puts the player on the block once the jury is open AND votes them out
PRE_JURY_EVICTIONS = 5  # 16 houseguests, a jury of 9, a final 2: the sixth eviction seats the first juror


def _walk_to_jury_block(stack) -> bool:
    """Engine levers only, until the player is nominated with the jury open (True) or this season cannot get there (False)."""
    ticks = 0
    for _ in range(1500):
        st = _engine(stack, "getGameState")
        r = _roles(st)
        if r["me"] in r["out"]:
            return False
        if len(r["out"]) >= PRE_JURY_EVICTIONS and r["me"] in r["nominees"] and st.get("phase") == "eviction":
            return True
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


def test_a_player_voted_onto_the_jury_gets_the_exit_interview_and_no_spectator_choice(_stack):  # noqa: F811
    for seed in SEEDS:
        _fresh(_stack, seed)
        sid = _session(_stack, f"orw797-{seed}")
        _send(_stack, sid, "I walk into the house.", f"orw797-{seed}-start")
        if not _walk_to_jury_block(_stack):
            continue
        for i in range(8):  # the eviction on typed turns
            if (_engine(_stack, "getGameState").get("pending") or {}).get("kind") == "exit-interview":
                break
            st = _engine(_stack, "getGameState")
            pend = st.get("pending")
            if pend and pend.get("kind") != "exit-interview" and _roles(st)["me"] not in _roles(st)["out"]:
                _decide(_stack, pend)
            _send(_stack, sid, f"I wait for the vote {i}.", f"orw797-{seed}-v{i}")
        st = _engine(_stack, "getGameState")
        if _roles(st)["me"] not in _roles(st)["out"] and (st.get("pending") or {}).get("kind") != "exit-interview":
            continue  # they survived this vote: next season
        break
    else:
        pytest.fail(f"none of the seeds {SEEDS} voted the player out with the jury open - re-pick")
    st = _engine(_stack, "getGameState")
    assert (st.get("pending") or {}).get("kind") == "exit-interview", f"the exit-interview card never appeared: {st.get('eviction')} {st.get('pending')}"
    _engine(_stack, "submitDecision", {"kind": "exit-interview", "vote": st["pending"]["stances"][0]})
    for i in range(3):
        _send(_stack, sid, f"Still typing {i}.", f"orw797-after-{i}")
        st = _engine(_stack, "getGameState")
        assert (st.get("pending") or {}).get("kind") != "spectator-choice", "a juror is offered the pre-jury watch-or-skip card"
    assert (st.get("player") or {}).get("status") == "jury", st.get("player")
    assert st.get("juryHouse"), "the juror has a jury house"
