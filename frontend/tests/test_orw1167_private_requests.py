"""ORW-1167 (season 3 prod audit, 12-01): one-to-one and go-off-alone requests that became group scenes. Paraphrased shapes and roles only; a fake engine; no model.
Case A (02:55Z): "go somewhere alone" (typed with a typo, no one named) read no cue, nothing moved, a houseguest walked over.
Case B (04:17Z): a held one-to-one; the location block never said the talk was private, and the narrator brought in a third houseguest.
Control: a group chat the player starts stays a group."""
import asyncio
import importlib

af = importlib.import_module("src.act_first")
pm = importlib.import_module("src.orwell_player_move")
ch = importlib.import_module("routes.chat_helpers")

ROSTER = {"npc:k": "Kai Role", "npc:v": "Valerie Role", "npc:j": "Javier Role"}


class FakeEngine:
    def __init__(self, outcome="accepted", room="storage-room"):
        self.calls, self.outcome, self.room = [], outcome, room

    async def get_game_state(self, user=None):
        return {"started": True, "house": [{"id": i, "name": n, "status": "active"} for i, n in ROSTER.items()]}

    async def game_status(self, user=None):
        return {"pending": None}

    async def whereabouts(self, user=None, **kw):
        return {"room": "backyard", "present": [{"id": "npc:v", "name": "Valerie Role"}, {"id": "npc:j", "name": "Javier Role"}], "nearby": [], "roomNames": {}}

    async def ask_to_talk_alone(self, npc, room=None, private=None, expected_beat_seq=None, user=None, invited=None, alone=None):
        self.calls.append(("ask", npc, room, private, bool(alone)))
        r = {"outcome": self.outcome}
        if self.outcome == "accepted":
            r.update(room=self.room, roomName="the storage room")
        return r

    async def resolve_player_move(self, text, key=None, user=None, **kw):
        self.calls.append(("resolve", kw.get("skip")))
        return {}


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_case_a_go_off_alone_with_a_typo_is_read():
    for t in ("go off somewhere alonne", "head somewhere outside alone", "I want to be alone", "get somewhere private"):
        assert af.private_talk_cue(t), t
    assert af.private_talk_intent("go off somewhere alonne", {"roster": ROSTER, "addressee": "npc:v"}) == {"alone": True}


def test_case_a_the_slot_sends_the_player_off_alone_and_says_nobody_follows():
    eng = FakeEngine()
    assert _run(pm.private_talk_before_narrator("go off somewhere alonne", "u1167a", "m1", previous_reply="", engine=eng)) is True
    assert ("ask", None, None, True, True) in eng.calls
    st = af.take_stash("u1167a")
    assert st["done"] == [("moveTo", {"room": "storage-room"}, True)]
    assert any("ALONE (engine truth)" in n and "nobody follows" in n for n in st["notes"])


def test_case_a_no_private_room_moves_nobody():
    eng = FakeEngine(outcome="occupied")
    assert _run(pm.private_talk_before_narrator("go off somewhere alone", "u1167b", "m2", previous_reply="", engine=eng)) is True
    st = af.take_stash("u1167b")
    assert st["done"] == [] and any("nobody walks over" in n for n in st["notes"])


def test_one_to_one_asks_that_main_missed_name_the_houseguest():
    ctx = {"roster": ROSTER, "addressee": "npc:k"}
    for t in ("can I talk to you alone?", "lets go somewhere private", "can I speak with Kai privately", "just the two of us, ok?", "talk to you in privte?"):
        assert af.private_talk_intent(t, ctx) == {"id": "npc:k", "name": "Kai Role"}, t
    eng = FakeEngine()
    assert _run(pm.private_talk_before_narrator("can I talk to Kai alone?", "u1167c", "m3", previous_reply="", engine=eng)) is True
    assert ("ask", "npc:k", None, True, False) in eng.calls


def test_case_b_the_location_block_states_the_private_talk():
    wa = {"room": "living-room", "present": [{"id": "npc:k", "name": "Kai Role"}], "nearby": [{"room": "hallway", "present": [{"id": "npc:v", "name": "Valerie Role"}]}],
          "privateTalk": {"with": {"id": "npc:k", "name": "Kai Role"}}}
    d = ch._whereabouts_barrier_directive(wa)
    assert "PRIVATE TALK (engine truth)" in d and "Kai Role" in d
    assert "nobody else is in earshot right now" in d and "Nothing locks the room" in d  # ORW-1523: no lock
    d = ch._whereabouts_barrier_directive({**wa, "privateTalk": {"with": {"id": "npc:k", "name": "Kai Role"}, "others": [{"id": "npc:v", "name": "Valerie Role"}], "asked": [{"name": "Valerie Role", "left": False}]}})
    assert "Valerie Role is here now too and hears every word" in d and "Valerie Role stayed" in d


def test_case_a_the_location_block_states_alone():
    d = ch._whereabouts_barrier_directive({"room": "storage-room", "present": [], "nearby": [], "alone": True})
    assert "ALONE (engine truth)" in d and "Nobody follows" in d


def test_control_a_group_chat_stays_a_group():
    ctx = {"roster": ROSTER, "addressee": "npc:k"}
    for t in ("hey everyone, lets all talk", "Kai, Valerie, can we talk?", "let's talk alone with Kai or Valerie", "should I go somewhere alone?", "I don't want to be alone"):
        assert af.private_talk_intent(t, ctx) is None, t
    eng = FakeEngine()
    assert _run(pm.private_talk_before_narrator("hey everyone, lets all talk", "u1167d", "m4", previous_reply="", engine=eng)) is False
    assert not eng.calls
    wa = {"room": "living-room", "present": [{"id": "npc:k", "name": "Kai Role"}, {"id": "npc:v", "name": "Valerie Role"}], "nearby": []}
    d = ch._whereabouts_barrier_directive(wa)
    assert "PRIVATE TALK" not in d and "ALONE (engine truth)" not in d
