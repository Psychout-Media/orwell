"""ORW-1357 (version 2): the web tier tells the engine what the player DID, once per live message before the briefing, behind ORWELL_ZONE_FOLLOWS_PLAYER (on by default). A name merely mentioned moves nobody. Roles only."""
import asyncio
from pathlib import Path

from src import orwell_player_move as pm
from src.settings import zone_follows_player_enabled

PEOPLE = [{"id": "npc:1", "name": "Wren Alder"}, {"id": "npc:2", "name": "Bram Kestrel"}, {"id": "npc:3", "name": "Juno Pike"}, {"id": "npc:4", "name": "Tobin Moss"}, {"id": "npc:5", "name": "Ines Vance"}]


class FakeEngine:
    def __init__(self, zone="poolside"):
        self.zone = zone
        self.joins = []
        self.reads = 0

    async def whereabouts(self, user=None):
        self.reads += 1
        return {"room": "backyard", **({"zone": self.zone} if self.zone else {}), "present": PEOPLE}

    async def join_conversation(self, message_id, user=None, text=None, call_over=None, addressed=None):
        self.joins.append({"id": message_id, "text": text, "call_over": list(call_over or []), "addressed": addressed})
        return {"moved": "none", "zone": self.zone, "with": []}


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_setting_is_on_by_default_and_can_be_turned_off(monkeypatch):
    monkeypatch.delenv("ORWELL_ZONE_FOLLOWS_PLAYER", raising=False)
    assert zone_follows_player_enabled() is True
    for off in ("0", "false", "off", "no"):
        monkeypatch.setenv("ORWELL_ZONE_FOLLOWS_PLAYER", off)
        assert zone_follows_player_enabled() is False


# 20+ sentences each way for the one closed address check.
NOT_ADDRESSED = [
    "I think Wren is lying", "Jo, don't tell Wren I said that", "Keep your voice down, Wren is right over there", "I'd never put Wren up", "between us, Wren is next",
    "Wren and Bram are close", "What does Wren think?", "Is Wren coming tonight?", "tell Wren hi", "Honestly Wren worries me", "So Wren is the target", "Do you trust Wren?",
    "Wren's plan is bad", "Wren is next", "Wrenfield is a nice town", "Hi everyone", "Ask Wren", "I saw Wren earlier", "Last night Wren said something", "Could Wren be lying",
    "Not Wren, Bram.", "Hey you", "", "   ", "Wren Alderman said so",
]
ADDRESSED = [
    "Wren, come here", "Hey Wren, what do you think?", "Wren?", "Wren!", "Wren", "Wren: a word", "Hi Wren, hello", "Okay, Wren, listen", "Wren - can we talk?", "Excuse me, Wren?",
    "Wren Alder, hi", "yo Wren!", "Well, Wren, what now", "Sorry Wren, one thing", "wren, hi", "  Wren , are you there", "Hello Wren! how are you", "So Wren, what's up", "Wren Alder?", "Hey, Wren!",
    "Oh Wren, you scared me",
]


def test_addressed_only_for_the_name_that_is_the_address():
    for t in NOT_ADDRESSED:
        got = pm.addressed_id(t, PEOPLE)
        assert got != "npc:1", f"wrongly addressed Wren: {t!r}"
    # the review's sentence addresses the first name only
    assert pm.addressed_id("Bram, don't tell Wren I said that", PEOPLE) == "npc:2"
    for t in ADDRESSED:
        assert pm.addressed_id(t, PEOPLE) == "npc:1", f"missed the address: {t!r}"


CALL = ["Wren, come over here", "Can you bring Wren over?", "Come over, Wren", "call over Juno", "summon Tobin", "beckon Ines"]
NOT_CALL = ["I think Wren is lying", "Don't tell Wren to come over", "I'd never ask Bram to join us", "Do you trust Wren?", "Keep your voice down, Wren is right over there",
            "tell Wren hi", "Wren and Bram are close", "Nobody should call Wren over", "What does Wren think?", "I saw Wren earlier", "Wren is next", "I won't bring Tobin over"]


def test_call_over_forms_and_denials():
    for t in CALL:
        assert pm.call_over_ids(t, PEOPLE), f"missed a call-over: {t!r}"
    for t in NOT_CALL:
        assert pm.call_over_ids(t, PEOPLE) == [], f"wrongly called someone over: {t!r}"
    # the first named decides: order of naming is kept
    assert pm.call_over_ids("Come over, Juno. Come over, Wren.", PEOPLE) == ["npc:3", "npc:1"]


def test_a_mention_sends_none_of_the_three(monkeypatch):
    monkeypatch.delenv("ORWELL_ZONE_FOLLOWS_PLAYER", raising=False)
    eng = FakeEngine()
    run(pm.join_conversation_before_narrator("I think Wren is lying", "u", "m1", engine=eng))
    assert eng.joins == [{"id": "m1", "text": "I think Wren is lying", "call_over": [], "addressed": None}]


def test_an_address_and_a_call_over_are_passed_on(monkeypatch):
    monkeypatch.delenv("ORWELL_ZONE_FOLLOWS_PLAYER", raising=False)
    eng = FakeEngine()
    run(pm.join_conversation_before_narrator("Bram, come over here", "u", "m2", engine=eng))
    assert eng.joins[0]["addressed"] == "npc:2" and eng.joins[0]["call_over"] == ["npc:2"]


def test_setting_off_makes_no_engine_call_at_all(monkeypatch):
    monkeypatch.setenv("ORWELL_ZONE_FOLLOWS_PLAYER", "0")
    eng = FakeEngine()
    assert run(pm.join_conversation_before_narrator("Wren, hi", "u", "m3", engine=eng)) is None
    assert eng.joins == [] and eng.reads == 0


def test_note_message_is_untouched(monkeypatch):
    seen = {}

    async def fake_call(name, args=None, user=None, **k):
        seen[name] = args
        return {"accepted": True}

    from src import orwell_engine
    monkeypatch.setattr(orwell_engine, "_call", fake_call)
    run(orwell_engine.note_message("m", user="u"))
    assert seen["noteMessage"] == {"messageId": "m"}  # the opt-in is the join call itself: nothing else on the wire changes


def test_a_room_without_zones_makes_no_join_call(monkeypatch):
    monkeypatch.delenv("ORWELL_ZONE_FOLLOWS_PLAYER", raising=False)
    eng = FakeEngine(zone=None)
    assert run(pm.join_conversation_before_narrator("Wren, hi", "u", "m4", engine=eng)) is None
    assert eng.joins == []


def test_an_engine_failure_is_soft(monkeypatch):
    monkeypatch.delenv("ORWELL_ZONE_FOLLOWS_PLAYER", raising=False)

    class Boom(FakeEngine):
        async def join_conversation(self, *a, **k):
            raise RuntimeError("down")

    assert run(pm.join_conversation_before_narrator("Wren, hi", "u", "m5", engine=Boom())) is None


def test_the_turn_calls_it_once_after_the_move_slots_and_before_the_briefing():
    src = (Path(__file__).resolve().parents[1] / "routes" / "chat_helpers.py").read_text(encoding="utf-8")
    assert src.count("join_conversation_before_narrator(message, user, client_msg_id)") == 1
    i_join = src.index("join_conversation_before_narrator(message, user, client_msg_id)")
    assert src.index("apply_escort(user, _escort, client_msg_id)") < i_join < src.index("_fe_src = front_end_context_sources(incognito=incognito)", i_join)
