"""ORW-1228 (Ryne 12-01, session e0639534): the narrator walks Darren into the player's empty bedroom and voices him asking the player something. `_auto_move_npc` dropped that arrival
("dropped unrequested arrival"), so the engine never had Darren there: the next turn the presence wall dropped him as a phantom, plan-commit saw nobody, and someone else answered.
Location is bidirectional (the story and the engine both move people, one record): a houseguest the narration brings into the player's room AND voices is committed. Mentioning someone
(ORW-210), or a houseguest the engine refuses (asleep, in a ceremony, locked elsewhere, evicted, not arrived), is still not placed. Roles only; SYNC tests (run_until_complete)."""
import asyncio
import importlib

al = importlib.import_module("src.agent_loop")
ch = importlib.import_module("routes.chat_helpers")
orwell_engine = importlib.import_module("src.orwell_engine")
llm_core = importlib.import_module("src.llm_core")

_HOUSE = [{"id": "npc:15", "name": "Darren Watkins"}, {"id": "npc:7", "name": "Camila Weimer"}]
_TURN1 = ('The bedroom door opens. Darren Watkins steps in and sits on the bed.\n\n@[Darren Watkins] "Should I be jealous?"')
_TURN1_UNVOICED = "The bedroom door opens. Darren Watkins steps in and sits on the bed. He says nothing."


def _run(c):
    return asyncio.get_event_loop().run_until_complete(c)


class _Engine:
    """A one-record fake engine: who stands where. `refuse` = ids the engine will not place (a hard reason)."""
    def __init__(self, refuse=()):
        self.where = {"npc:15": "living-room", "npc:7": "bedroom-a"}
        self.player = "bedroom-a"
        self.refuse = set(refuse)
        self.calls = []

    async def whereabouts(self, user=None, **kw):
        return {"room": self.player, "present": [{"id": i, "name": n} for i, n in (("npc:15", "Darren Watkins"), ("npc:7", "Camila Weimer")) if self.where[i] == self.player], "nearby": []}

    async def move_houseguest(self, hid, room, user=None):
        self.calls.append((hid, room))
        if hid in self.refuse:
            return {"status": "illegal", "whereabouts": {}}
        self.where[hid] = room
        return {"status": "moved", "whereabouts": {}}


def _wire(monkeypatch, eng, moves):
    async def fake_llm(*a, **k):
        return moves
    monkeypatch.setattr(llm_core, "llm_call_async", fake_llm)
    monkeypatch.setattr(orwell_engine, "move_houseguest", eng.move_houseguest)
    monkeypatch.setattr(orwell_engine, "whereabouts", eng.whereabouts)
    ch._DESYNC_REGROUND.pop("o1228", None)


_MOVE = '{"moves":[{"id":"npc:15","room":"bedroom-a"}]}'


def test_a_voiced_arrival_into_the_players_room_is_committed(monkeypatch):
    eng = _Engine()
    _wire(monkeypatch, eng, _MOVE)
    n = _run(al._auto_move_npc(_TURN1, "I wait on the bed.", _HOUSE, "u", "m", {}, "o1228"))
    assert n == 1 and eng.where["npc:15"] == "bedroom-a", "Darren is in the player's room in the engine's record"


def test_main_behaviour_an_untagged_mention_is_still_not_pulled_in(monkeypatch):
    eng = _Engine()
    _wire(monkeypatch, eng, _MOVE)
    n = _run(al._auto_move_npc(_TURN1_UNVOICED, "I wait on the bed.", _HOUSE, "u", "m", {}, "o1228"))
    assert n == 0 and eng.calls == [] and eng.where["npc:15"] == "living-room"


def test_negative_control_a_houseguest_the_engine_refuses_is_not_committed_and_the_narrator_is_corrected(monkeypatch):
    for why in ("asleep", "ceremony", "locked in a talk elsewhere", "evicted", "not arrived"):
        eng = _Engine(refuse={"npc:15"})  # the engine's hard reason, whatever it is, is an illegal move
        _wire(monkeypatch, eng, _MOVE)
        n = _run(al._auto_move_npc(_TURN1, "I wait on the bed.", _HOUSE, "u", "m", {}, "o1228"))
        assert n == 0 and eng.where["npc:15"] == "living-room", why
        seg = ch._DESYNC_REGROUND.get("o1228") or ""
        assert "RE-GROUND ON WHO CAME" in seg and "Darren Watkins" in seg, why
        assert "WHO LEFT" not in seg, why


def test_an_unknown_name_the_engine_cannot_place_is_not_relayed(monkeypatch):
    eng = _Engine()
    _wire(monkeypatch, eng, '{"moves":[{"id":"npc:99","room":"bedroom-a"}]}')
    n = _run(al._auto_move_npc('@[Zed Nobody] "Hi."', "I wait.", _HOUSE, "u", "m", {}, "o1228"))
    assert n == 0 and eng.calls == []


def test_voicing_matcher():
    assert al._narration_voices(_TURN1, "Darren Watkins")
    assert al._narration_voices('Darren comes in.\n\n@[Darren] "Hi."', "Darren Watkins")
    assert not al._narration_voices('@[Darren Watkins] "Hi."\n\nHe walks out.', "Darren Watkins"), "already speaking when the reply opens: not an entrance" 
    assert not al._narration_voices(_TURN1_UNVOICED, "Darren Watkins")
    assert not al._narration_voices(_TURN1, "Camila Weimer")
