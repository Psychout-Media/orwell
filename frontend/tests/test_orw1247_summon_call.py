"""ORW-1247 S9 (TC-2.10): the web tier reads the player's call for a houseguest in ANOTHER room (the closed forms only) and asks the engine's summon rule. Invented names; no engine, no model."""
import asyncio
from pathlib import Path

from src import summon_call as sc

PEOPLE = [{"id": "npc:1", "name": "Wren Alder"}, {"id": "npc:2", "name": "Bo Kestrel"}, {"id": "npc:3", "name": "Juno Pike"}, {"id": "npc:4", "name": "Tal Moss"}, {"id": "npc:5", "name": "Ida Vance"}]


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


class FakeEngine:
    def __init__(self, here=("npc:5",), answer=None):
        self.here = list(here)
        self.answer = answer if answer is not None else {"outcome": "comes", "cue": "comes over when you call"}
        self.summons = []
        self.reads = 0

    async def get_game_state(self, user=None):
        self.reads += 1
        return {"house": [{**p, "status": "active"} for p in PEOPLE] + [{"id": "npc:9", "name": "Gone Away", "status": "evicted"}]}

    async def whereabouts(self, user=None):
        return {"room": "living-room", "present": [p for p in PEOPLE if p["id"] in self.here]}

    async def summon_houseguest(self, hid, mid, user=None):
        self.summons.append((hid, mid))
        return self.answer


def on(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.delenv("ORWELL_FLAGS_OFF", raising=False)


CALLS = [("Wren, come here", "npc:1"), ("Hey Juno, what do you think?", "npc:3"), ("Bo?", "npc:2"), ("I call Wren over", "npc:1"), ("I wave Juno over", "npc:3"), ("I beckon Tal over.", "npc:4"),
         ("I ask Bo to come over", "npc:2"), ("I invite Wren to join me", "npc:1"), ("I tell Juno to join us", "npc:3"), ("call Tal over", "npc:4"), ("Please call Bo over", "npc:2"), ("Juno Pike, a word", "npc:3"),
         ("Okay, Wren, listen", "npc:1"), ("I smile and call Bo over", "npc:2"), ("Bo, I wave Juno over", "npc:2")]
NOT_CALLS = ["I think Wren is lying", "Don't tell Wren to come over", "tell Wren hi", "Do you trust Juno?", "Wren and Bo are close", "What does Tal think?", "I saw Bo earlier", "Wren is next",
             "I think Juno is coming for you", "Is Wren coming to the comp?", "I bet Bo comes crawling back", 'I said "Wren, come here" yesterday', "I wish Wren would come over", "They call Wren over every time",
             "I called Juno over yesterday", "Juno joins us later", "I call Wren a liar", "should I call Wren over?", "if I wave Juno over she'll hear", "maybe I call Tal over", "I want to call Bo over", "I'll call Wren over",
             "I won't wave Juno over", "Jo said I should call Wren over", "Wren, stay where you are", "Wren, don't come over", "Juno, never mind", "Bo, I'll talk to you later", "Tell Tal to come over", "Wren keeps coming at me",
             "Hi everyone", "", "   "]


def test_every_call_form_is_read_and_every_other_sentence_calls_nobody():
    for text, who in CALLS:
        assert sc.called_in_other_room(text, PEOPLE) == who, f"missed: {text!r}"
    for text in NOT_CALLS:
        assert sc.called_in_other_room(text, PEOPLE) is None, f"wrongly summoned: {text!r}"


def test_only_a_houseguest_in_another_room_can_be_summoned():
    absent = [p for p in PEOPLE if p["id"] != "npc:1"]
    assert sc.called_in_other_room("I call Wren over", absent) is None  # Wren is in the player's room: the zones rule's, not this one
    assert sc.called_in_other_room("I call Wren over and I wave Juno over", absent) == "npc:3"
    assert sc.called_in_other_room("Juno, come here", []) is None


def test_with_the_setting_off_nothing_is_read_and_no_engine_call_is_made(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "0")  # ORW-1247: unset is ON now; these cases test the setting off
    eng = FakeEngine()
    assert run(sc.summon_before_narrator("Wren, come here", "u", "m1", engine=eng)) is None
    assert eng.summons == [] and eng.reads == 0
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.setenv("ORWELL_FLAGS_OFF", "1")
    assert run(sc.summon_before_narrator("Wren, come here", "u", "m1", engine=eng)) is None
    assert eng.summons == [] and eng.reads == 0


def test_a_call_asks_the_engine_once_with_the_message_id(monkeypatch):
    on(monkeypatch)
    eng = FakeEngine()
    res = run(sc.summon_before_narrator("Wren, come here", "u", "m7", engine=eng))
    assert res == {"outcome": "comes", "cue": "comes over when you call"}
    assert eng.summons == [("npc:1", "m7")]


def test_a_mention_or_a_houseguest_already_here_makes_no_engine_call(monkeypatch):
    on(monkeypatch)
    for text in ["I think Wren is lying", "Ida, come here"]:  # Ida is in the room
        eng = FakeEngine(here=("npc:5",))
        assert run(sc.summon_before_narrator(text, "u", "m2", engine=eng)) is None
        assert eng.summons == []
    eng = FakeEngine()
    assert run(sc.summon_before_narrator("Wren, come here", "u", None, engine=eng)) is None  # no message id: nothing to key the answer on
    assert eng.summons == []


def test_an_evicted_houseguest_is_never_called(monkeypatch):
    on(monkeypatch)
    eng = FakeEngine()
    assert run(sc.summon_before_narrator("Gone, come here", "u", "m3", engine=eng)) is None
    assert eng.summons == []


def test_the_engine_saying_not_applicable_or_failing_is_soft(monkeypatch):
    on(monkeypatch)

    class Null(FakeEngine):
        async def summon_houseguest(self, *a, **k):
            return None

    class Boom(FakeEngine):
        async def summon_houseguest(self, *a, **k):
            raise RuntimeError("down")

    assert run(sc.summon_before_narrator("Wren, come here", "u", "m4", engine=Null())) is None
    assert run(sc.summon_before_narrator("Wren, come here", "u", "m5", engine=Boom())) is None


def test_the_turn_calls_it_after_the_player_act_and_before_the_briefing_only_under_the_setting():
    src = (Path(__file__).resolve().parents[1] / "routes" / "chat_helpers.py").read_text(encoding="utf-8")
    call = "await summon_before_narrator(message, user, client_msg_id)"
    assert src.count(call) == 1
    i = src.index(call)
    assert src.index("apply_escort(user, _escort, client_msg_id)") < i < src.index("_fe_src = front_end_context_sources(incognito=incognito)", i)
    assert "if _wf_summon():" in src[i - 300:i]


def test_the_engine_wrapper_sends_exactly_the_request(monkeypatch):
    from src import orwell_engine
    seen = {}

    async def fake_call(name, args=None, user=None, **k):
        seen[name] = args
        return {"outcome": "comes", "cue": "x"}

    monkeypatch.setattr(orwell_engine, "_call", fake_call)
    run(orwell_engine.summon_houseguest("npc:1", "m9", user="u"))
    assert seen["summonHouseguest"] == {"id": "npc:1", "messageId": "m9"}
