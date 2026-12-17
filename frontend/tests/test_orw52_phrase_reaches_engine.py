"""ORW-52 slice 2, step 1: the engine keeps a confided phrase only when `resolvePlayerMove` has seen THIS message's own words (the same message `noteMessage` announced). Every FE slot that takes the move's place
(the reading's dispose, act-first, the ordinary parser) must therefore end by handing the engine the player's real text, so a confidence typed in the same line as a walk still carries its phrase.
A recording engine stands in for the real one; the slots under test are the real ones. Roles only."""
import asyncio
import importlib

import pytest

rt = importlib.import_module("src.reading_turn")
pm = importlib.import_module("src.orwell_player_move")
rd = importlib.import_module("src.reading_dispose")

U = "orw52-user"
TEXT = "Let's go to the kitchen. Kai, I'm only telling you: I carry a second secret about myself."
STATE = {"started": True, "house": [{"id": "npc:k", "name": "Kai Role", "status": "active"}]}
STATUS = {"started": True, "pending": None, "timeOfDay": "afternoon"}
WA = {"room": "lounge", "present": [{"id": "npc:k"}], "nearby": []}


class Engine:
    """Records every resolvePlayerMove the slots make; every other engine read is a canned, empty-ish answer."""
    def __init__(self):
        self.resolved = []
        self.calls = []

    async def resolve_player_move(self, text, key=None, user=None, **kw):
        self.resolved.append({"text": text, "skip": kw.get("skip")})
        return {"playerMove": None, "whereabouts": WA}

    async def get_game_state(self, user=None, **kw):
        return STATE

    async def game_status(self, user=None, **kw):
        return STATUS

    async def whereabouts(self, user=None, **kw):
        return WA

    def __getattr__(self, name):
        async def any_call(*a, **kw):
            self.calls.append(name)
            return {}
        return any_call


@pytest.fixture(autouse=True)
def _clean():
    rt.clear()
    pm._DECIDED.discard(U)
    yield
    rt.clear()


def P(kind, ids=(), room=None):
    return {"kind": kind, "targets": {"ids": list(ids), "room": room}, "words": "x", "pressed": []}


def _read(proposals):
    rt.start_turn(U)
    rt.put(U, "m1", {"outcome": "read", "proposals": proposals})


def _last_real_text_seen(eng):
    return bool(eng.resolved) and eng.resolved[-1]["text"] == TEXT


def test_a_walk_and_a_confidence_in_one_line_still_hands_the_engine_the_real_words_the_reading_owns_it():
    eng = Engine()
    _read([P("move", room="kitchen"), P("confide", ids=["npc:k"])])
    owned = asyncio.run(rd.dispose_before_narrator(TEXT, U, "m1", engine=eng))
    assert owned is True, "the reading should own a plain walk"
    assert _last_real_text_seen(eng), f"the engine never saw the player's own words after the reading's walk: {eng.resolved}"


def test_a_walk_and_a_confidence_in_one_line_act_first_from_the_reading_hands_the_engine_the_real_words():
    eng = Engine()
    _read([P("move", room="kitchen"), P("confide", ids=["npc:k"])])
    owned = asyncio.run(pm.act_first_before_narrator(TEXT, U, "m1", engine=eng))
    assert owned is True, "act-first should own a plain walk the reading read"
    assert _last_real_text_seen(eng), f"act-first owned the turn but the engine never saw the real words last: {eng.resolved}"


def test_a_plain_confiding_turn_reaches_the_engine_through_the_ordinary_slot():
    eng = Engine()
    _read([P("confide", ids=["npc:k"])])
    asyncio.run(pm.hand_engine_the_words_before_narrator(TEXT, U, "m1", engine=eng))
    assert _last_real_text_seen(eng), f"the ordinary slot did not pass the real words: {eng.resolved}"
