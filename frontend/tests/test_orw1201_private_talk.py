"""ORW-1201: a plain request for a private talk ("start my one on one with Kai.") commits the engine's askToTalkAlone (private) before the narrator. Roles only; a fake engine; no model."""
import asyncio
import importlib
import pathlib

af = importlib.import_module("src.act_first")
pm = importlib.import_module("src.orwell_player_move")

ROSTER = {"npc:k": "Kai Role", "npc:v": "Valerie Role", "npc:j": "Javier Role"}
PROD = "start my one on one with Kai."


class FakeEngine:
    def __init__(self, outcome="accepted", room="hoh-room"):
        self.calls, self.outcome, self.room = [], outcome, room

    async def get_game_state(self, user=None):
        return {"started": True, "house": [{"id": i, "name": n, "status": "active"} for i, n in ROSTER.items()]}

    async def game_status(self, user=None):
        return {"pending": None}

    async def whereabouts(self, user=None, **kw):
        return {"room": "dining-room", "present": [{"id": "npc:v", "name": "Valerie Role"}, {"id": "npc:j", "name": "Javier Role"}], "nearby": [], "roomNames": {}}

    async def ask_to_talk_alone(self, npc, room=None, private=None, expected_beat_seq=None, user=None, invited=None):
        self.calls.append(("ask", npc, room, private))
        r = {"outcome": self.outcome}
        if self.outcome == "accepted":
            r.update(room=self.room, roomName="the HOH room")
        return r

    async def resolve_player_move(self, text, key=None, user=None, **kw):
        self.calls.append(("resolve", kw.get("skip")))
        return {}


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_the_prod_text_reads_as_a_private_talk_with_kai():
    assert af.private_talk_cue(PROD)
    assert af.private_talk_intent(PROD, {"roster": ROSTER}) == {"id": "npc:k", "name": "Kai Role"}
    assert af._CUE.search(PROD)  # act-first is at least consulted


def test_the_phrasings_each_name_one_houseguest():
    for t in ("I want a one-on-one with Kai", "Kai, can we do a 1 on 1?", "lets do a 1:1 Kai", "I'd like to talk alone with Kai", "can I have a private word with Kai", "a word with Kai please",
              "pull Kai aside", "Start my chat alone with Kai", "I talk privately with Kai"):
        assert af.private_talk_intent(t, {"roster": ROSTER}) == {"id": "npc:k", "name": "Kai Role"}, t
    assert af.private_talk_intent("pull her aside", {"roster": ROSTER, "recent_ids": ["npc:v"]})["id"] == "npc:v"
    assert af.private_talk_intent("let's talk alone", {"roster": ROSTER, "addressee": "npc:j"})["id"] == "npc:j"


def test_negative_controls_commit_nothing():
    for t in ("I don't want a one on one with Kai", "should I ask Kai for a one on one?", "what if I had a one on one with Kai", "oh sure, a one on one with Kai, great idea",
              "I had a one on one with Kai yesterday", "I never talk alone with Kai", "I wonder whether Kai wants a one on one", "hello Kai", "let's talk alone", "a one on one with Kai or Valerie"):
        assert af.private_talk_intent(t, {"roster": ROSTER}) is None, t


def test_accept_commits_a_private_ask_and_walks_both_before_the_narrator():
    eng = FakeEngine()
    assert _run(pm.private_talk_before_narrator(PROD, "u1201a", "m1", previous_reply="", engine=eng)) is True
    assert ("ask", "npc:k", None, True) in eng.calls  # private: the engine picks the room and holds both
    assert ("resolve", ["move", "bed"]) in eng.calls
    st = af.take_stash("u1201a")
    assert st["done"] == [("moveTo", {"room": "hoh-room"}, True)]
    assert any("PRIVATE TALK" in n and "AGREED" in n for n in st["notes"])


def test_a_decline_is_voiced_and_nothing_moves():
    eng = FakeEngine(outcome="declined")
    assert _run(pm.private_talk_before_narrator(PROD, "u1201b", "m2", previous_reply="", engine=eng)) is True
    st = af.take_stash("u1201b")
    assert st["done"] == [] and any("said NO" in n and "NEVER write Kai Role walking off" in n for n in st["notes"])
    assert pm.escort_declined_ids("u1201b") == {"npc:k"}


def test_a_negation_calls_no_engine_lever():
    eng = FakeEngine()
    assert _run(pm.private_talk_before_narrator("I don't want a one on one with Kai", "u1201c", "m3", previous_reply="", engine=eng)) is False
    assert not eng.calls


def test_the_slot_is_wired_before_act_first():
    src = (pathlib.Path(__file__).resolve().parents[1] / "routes" / "chat_helpers.py").read_text()
    assert src.index("private_talk_before_narrator(message") < src.index("act_first_before_narrator(message")
