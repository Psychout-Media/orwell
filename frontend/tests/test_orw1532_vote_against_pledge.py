"""ORW-1532: a pledge to vote a named houseguest OUT is a typed promise the reading proposes and the engine records; no keyword gate is involved (no model calls, roles only)."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from src import reading_call as rc  # noqa: E402
from src import reading_dispose as rd  # noqa: E402

ROSTER = {"npc:1": "Role One", "npc:2": "Role Two"}
ROOMS = ["kitchen", "living-room"]
#: wording with none of the old back-fill's signal words in it
SAID = "Role Two walks out that door and I am the reason."


def _raw(proposals):
    return [{"name": rc.TOOL_NAME, "arguments": {"proposals": proposals}}]


def _pledge(ids, subject="npc:2"):
    pr = {"what": "evict-vote", "conditional": False, **({"subject": subject} if subject else {})}
    return {"kind": "promise", "targets": {"ids": ids}, "words": SAID, "pressed": [], "promise": pr}


class _Engine:
    def __init__(self):
        self.calls = []

    async def dispose_promise(self, what, to, subject=None, text=None, conditional=False, expected_beat_seq=None, idempotency_key=None, user=None):
        self.calls.append((what, list(to), subject))
        return {"outcome": "recorded", "what": what, "to": list(to), "heardBy": []}

    async def get_game_state(self, user=None):
        return {"started": True, "house": [{"id": i, "name": n, "status": "active"} for i, n in ROSTER.items()]}

    async def whereabouts(self, user=None):
        return {"room": "kitchen"}

    async def game_status(self, user=None):
        return {}


def test_the_tool_offers_the_vote_against_kind():
    item = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]
    assert "evict-vote" in item["properties"]["promise"]["properties"]["what"]["enum"]


def test_a_vote_against_keeps_its_target_and_is_dropped_without_one():
    out = rc.validate(_raw([_pledge(["npc:1"]), _pledge(["npc:1"], subject=None), _pledge(["npc:1"], subject="npc:9")]), roster=ROSTER, rooms=ROOMS)
    assert out[0]["promise"] == {"what": "evict-vote", "conditional": False, "subject": "npc:2"}
    assert "promise" not in out[1] and "promise" not in out[2]  # the target is never guessed from who was spoken to


def test_a_read_pledge_reaches_the_engine_with_no_keyword_gate(monkeypatch):
    from src import agent_loop as al
    assert not al._PROMISE_SIGNAL_RE.search(SAID)  # the old gate would never have seen it
    monkeypatch.setattr(rc, "enabled", lambda: True)
    eng = _Engine()
    reading = {"outcome": "read", "proposals": rc.validate(_raw([_pledge(["npc:1"])]), roster=ROSTER, rooms=ROOMS)}
    asyncio.run(rd.dispose_before_narrator(SAID, "v1", "m1", engine=eng, reading=reading))
    assert eng.calls == [("evict-vote", ["npc:1"], "npc:2")]
    assert rd.promise_took("v1", SAID)


def test_said_to_nobody_by_name_still_reaches_the_engine():
    eng = _Engine()
    rd._PROMISE_TOOK.pop("v2", None)
    assert asyncio.run(rd.dispose_promises([_pledge([])], user="v2", text=SAID, roster=ROSTER, engine=eng)) == 1
    assert eng.calls == [("evict-vote", ["npc:2"], "npc:2")]  # the engine takes who heard it from the earshot


def test_an_out_of_character_aside_is_never_recorded():
    eng = _Engine()
    rd._PROMISE_TOOK.pop("v3", None)
    assert asyncio.run(rd.dispose_promises([_pledge(["npc:1"])], user="v3", text="((Role Two is going home if I get a say))", roster=ROSTER, engine=eng)) == 0
    assert not eng.calls and not rd.promise_took("v3")
