"""ORW-1290 (dev practice season, turn 110): a private-talk ask that names a place asks the engine for that place (not private); a phrase the engine cannot read falls back to its own pick. Roles only."""
import asyncio
import importlib

import pytest

importlib.import_module("src.agent_tools")
pm = importlib.import_module("src.orwell_player_move")


@pytest.mark.parametrize("text,room", [
    ("Megan, I'm sorry. Can we talk in private for a minute? I go to the backyard with her.", "backyard"),
    ("Can we talk privately? Let's head over to the kitchen.", "kitchen"),
    ("Can we talk in private for a minute?", None),
    ("I take her aside and say \"go to the pool\" quietly. Can we talk alone?", None),
])
def test_named_room_phrase(text, room):
    assert pm.named_room_phrase(text) == room


class _Engine:
    def __init__(self, first, second=None):
        self.calls = []
        self.results = [first] + ([second] if second else [])

    async def get_game_state(self, user=None):
        return {"started": True, "house": [{"id": "npc:1", "name": "Role Alpha", "status": "active"}]}

    async def game_status(self, user=None):
        return {"pending": None}

    async def whereabouts(self, user=None):
        return {"room": "bathroom", "present": [{"id": "npc:1", "name": "Role Alpha"}]}

    async def ask_to_talk_alone(self, npc_id, room=None, private=None, **kw):
        self.calls.append((room, private))
        return self.results[min(len(self.calls) - 1, len(self.results) - 1)]

    async def resolve_player_move(self, *a, **k):
        return {}


def _run(eng, text):
    return asyncio.new_event_loop().run_until_complete(pm.private_talk_before_narrator(text, "u1290", "c1", engine=eng))


def test_the_named_room_goes_to_the_engine_and_the_note_says_shared():
    eng = _Engine({"outcome": "accepted", "room": "backyard", "roomName": "the backyard"})
    assert _run(eng, "Role Alpha, can we talk in private? I go to the backyard with her.") is True
    assert eng.calls == [("backyard", False)]  # a plain ask to that place; the player's own words walk them there


def test_an_unreadable_room_falls_back_to_the_engines_own_pick():
    eng = _Engine({"outcome": "unknown-room"}, {"outcome": "accepted", "room": "storage-room", "roomName": "the storage room"})
    assert _run(eng, "Role Alpha, can we talk in private? I go to the zorp with her.") is True
    assert eng.calls == [("zorp", False), (None, True)]
