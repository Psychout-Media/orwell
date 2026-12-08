"""ORW-1560: a refused walk tells the narrator why and where the player still is; a night that ran says where the player wakes."""
import asyncio
import json

from src import orwell_engine, orwell_player_move as pm, tool_implementations as ti


class _Engine:
    async def resolve_player_move(self, *a, **k):
        return {}


def test_a_locked_door_is_voiced_with_its_reason_and_the_room_the_player_is_still_in(monkeypatch):
    async def move(content, owner=None):
        return {"output": json.dumps({"room": "living-room", "moveRefused": {"reason": "bedroom-locked", "detail": "the bedroom door is locked"}}), "exit_code": 0}

    stash = {}
    monkeypatch.setattr(ti, "do_move_to", move)
    from src import act_first as af
    monkeypatch.setattr(af, "put_stash", lambda key, val: stash.update(val))
    asyncio.run(pm.commit_acts([("moveTo", {"room": "bedroom-a"})], text="I walk into the bedroom.", user="u-1560", client_msg_id="m1", engine=_Engine(), outcome="read", names={}, here="living-room", ctx={}, previous_reply=None))
    note = " ".join(stash["notes"])
    assert "did NOT get into the bedroom a because the bedroom door is locked" in note and "still in the living room" in note
    assert "BLOCKED" not in note


def test_the_night_says_where_the_player_wakes_and_a_held_bedtime_does_not(monkeypatch):
    async def where(user=None, **k):
        return {"room": "bedroom-a"}

    monkeypatch.setattr(orwell_engine, "whereabouts", where)
    out = asyncio.run(ti._with_wake_place({"day": 2}, "u"))
    assert "slept in the bedroom a and wakes there" in out["wakeNote"]
    held = {"held": {"next": "bedtime"}}
    assert asyncio.run(ti._with_wake_place(held, "u")) == held
