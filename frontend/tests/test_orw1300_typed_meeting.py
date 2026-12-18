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


def test_a_read_meeting_call_reaches_the_engine_hand_off_through_dispose():
    """ORW-1696: the `note_meeting_read` call inside `_dispose` is the only door the typed call walks through. Stubbed engine, roles only."""
    from src import reading_dispose as rdisp
    from src import reading_intents as ri

    claim = {"accused": "npc:1", "claim": "going-after", "object": "npc:2"}
    handed = []

    class Eng:
        async def game_status(self, user=None):
            return {"pending": {}, "started": True}

        async def whereabouts(self, user=None, **k):
            return {"room": "living-room", "zone": "z", "present": []}

        async def get_game_state(self, user=None, **k):
            return {"started": True, "house": []}

        async def resolve_player_move(self, *a, **k):
            return {"playerMove": None}

        def note_meeting_read(self, user, client_msg_id, meeting):
            handed.append((user, client_msg_id, meeting))

    def run(props):
        ri.clear("u")
        reading = {"proposals": props, "outcome": "read", "latencyMs": 1.0}
        return asyncio.run(rdisp.dispose_before_narrator("they are after the other one", "u", "m7", engine=Eng(), reading=reading))

    run([{"kind": "talk", "targets": {"ids": [], "room": None}, "words": "x", "pressed": []}, {"kind": "meeting-call", "meeting": claim}])
    assert handed == [("u", "m7", claim)]  # this message's own id, the claim as read
    handed.clear()
    run([{"kind": "talk", "targets": {"ids": [], "room": None}, "words": "x", "pressed": []}])
    assert handed == [("u", "m7", None)]  # a reading with no meeting call hands over None, so no stale call is held
