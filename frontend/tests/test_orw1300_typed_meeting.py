"""ORW-1300 (the meeting call, slice 2): the reading's typed meeting call reaches the engine call for that message, and no other. Roles only; stubbed transport."""
import asyncio

from src import orwell_engine as oe
from src import reading_dispose as rd


def test_the_first_meeting_call_is_what_the_engine_is_handed():
    claim = {"accused": "npc:1", "claim": "going-after", "object": "npc:2"}
    assert rd.meeting_from([{"kind": "talk"}, {"kind": "meeting-call", "meeting": claim}]) == claim
    assert rd.meeting_from([{"kind": "meeting-call", "meeting": {}}]) == {}
    assert rd.meeting_from([{"kind": "talk"}]) is None


def _sent(monkeypatch, key):
    seen = {}

    async def fake_call(name, args, user=None):
        seen.update(args)
        return {}

    monkeypatch.setattr(oe, "_call", fake_call)
    asyncio.run(oe.resolve_player_move("x", key, user="u"))
    return seen


def test_only_this_messages_call_carries_it(monkeypatch):
    oe.note_meeting_read("u", "m1", {})
    assert _sent(monkeypatch, "move:m1")["meeting"] == {}
    assert "meeting" not in _sent(monkeypatch, "move:m2")
    oe.note_meeting_read("u", "m3", None)
    assert "meeting" not in _sent(monkeypatch, "move:m1")
