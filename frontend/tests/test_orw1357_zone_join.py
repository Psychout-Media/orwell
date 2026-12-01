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


CALL = ["I call Wren over", "I wave Juno over", "I beckon Tobin over", "I motion Ines over", "I ask Juno to come over", "I invite Bram to join me", "I tell Tobin to join us", "I ask Ines to sit with me",
        "I invite Wren to sit with us", "call Juno over", "Please call Tobin over", "wave Ines over", "beckon Bram over", "call over Juno", "I signal Bram over", "I ask Juno to join us",
        "I tell Bram to come over", "I invite Ines to come over", "I wave Wren over and smile", "First I call Tobin over"]
NOT_CALL = ["I think Wren is lying", "Don't tell Wren to come over", "I'd never ask Bram to join us", "Do you trust Wren?", "Keep your voice down, Wren is right over there", "tell Wren hi",
            "Wren and Bram are close", "Nobody should call Wren over", "What does Wren think?", "I saw Wren earlier", "Wren is next", "I won't bring Tobin over",
            "I think Juno is coming for you", "Jo, I think Juno is coming for me", "Is Wren coming to the comp?", "I bet Wren comes crawling back", "Wren and Bram are coming after me",
            'I said "Wren, come here" yesterday', "I wish Wren would come over", "Hope Wren comes over later", "They call Wren over every time", "I called Juno over yesterday", "Juno joins us later",
            "I call Wren a liar", "I tell Bram to leave", "I ask Juno about the vote", "She waves Tobin over", "Bram wants Ines to join him", "I invite you to join me", "Wren keeps coming at me",
            "Bring Juno over, not Wren", "Tell Ines to come over"]


def test_call_over_forms_and_denials():
    for t in CALL:
        assert pm.call_over_ids(t, PEOPLE), f"missed a call-over: {t!r}"
    for t in NOT_CALL:
        assert pm.call_over_ids(t, PEOPLE) == [], f"wrongly called someone over: {t!r}"
    # each form applies to its own object only; the order of naming is kept
    assert pm.call_over_ids("I call Wren over", PEOPLE) == ["npc:1"]
    assert pm.call_over_ids("I call Juno over. I wave Wren over.", PEOPLE) == ["npc:3", "npc:1"]


STAY = ["Wren, stay where you are", "Wren, stay there", "Wren, don't come over", "Wren, do not come over here", "Wren, wait there", "Wren, never mind", "Wren, not you", "Wren, I'll talk to you later",
        "Hey Wren, stay put", "Wren, hold on a moment", "Wren: stay", "Wren? never mind"]


def test_an_address_that_tells_them_to_stay_moves_nobody_and_quotes_count_for_nothing():
    for t in STAY:
        assert pm.addressed_id(t, PEOPLE) is None, f"told to stay but still addressed: {t!r}"
    assert pm.addressed_id("Wren, come here", PEOPLE) == "npc:1"
    assert pm.addressed_id('"Wren, come here" I said yesterday', PEOPLE) is None
    assert pm.addressed_id("Juno, I think Wren is coming for me", PEOPLE) == "npc:3"
    assert pm.call_over_ids("Juno, I think Wren is coming for me", PEOPLE) == []


def test_a_mention_sends_none_of_the_three(monkeypatch):
    monkeypatch.delenv("ORWELL_ZONE_FOLLOWS_PLAYER", raising=False)
    eng = FakeEngine()
    run(pm.join_conversation_before_narrator("I think Wren is lying", "u", "m1", engine=eng))
    assert eng.joins == [{"id": "m1", "text": "I think Wren is lying", "call_over": [], "addressed": None}]


def test_an_address_and_a_call_over_are_passed_on(monkeypatch):
    monkeypatch.delenv("ORWELL_ZONE_FOLLOWS_PLAYER", raising=False)
    eng = FakeEngine()
    run(pm.join_conversation_before_narrator("Bram, I wave Juno over", "u", "m2", engine=eng))
    assert eng.joins[0]["addressed"] == "npc:2" and eng.joins[0]["call_over"] == ["npc:3"]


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
    monkeypatch.setenv("ORWELL_BED_TRADES", "0")  # ORW-1157 sends its own opt-in by default; this test is about the zone opt-in alone
    run(orwell_engine.note_message("m", user="u"))
    assert seen["noteMessage"] == {"messageId": "m"}  # nothing opted in: byte-identical on the wire
    orwell_engine.mark_zone_aware("u")
    run(orwell_engine.note_message("m", user="u"))
    assert seen["noteMessage"] == {"messageId": "m", "zoneAware": True}
    run(orwell_engine.note_message("m", user="u"))
    assert seen["noteMessage"] == {"messageId": "m"}  # once: the mark is consumed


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


def test_the_turn_opts_the_announcement_in_only_with_the_setting_on(monkeypatch):
    import importlib
    from src import orwell_engine
    chat_helpers = importlib.import_module("routes.chat_helpers")
    seen = []

    async def fake_note(message_id, user=None, **kw):
        seen.append("u" in orwell_engine._ZONE_AWARE_NEXT)
        orwell_engine._ZONE_AWARE_NEXT.discard("u")
        return {"accepted": True}

    monkeypatch.setattr(orwell_engine, "note_message", fake_note)
    monkeypatch.delenv("ORWELL_ZONE_FOLLOWS_PLAYER", raising=False)
    run(chat_helpers.note_player_message("c1", "u"))
    monkeypatch.setenv("ORWELL_ZONE_FOLLOWS_PLAYER", "0")
    run(chat_helpers.note_player_message("c2", "u"))
    assert seen == [True, False]


# Third pass: a call-over (or approach) counts only as an act stated plainly now.
ASKED_OR_SUPPOSED = ["should I call Wren over?", "if I wave Wren over she'll hear", "Should I wave Juno over?", "what if I call Tobin over", "maybe I call Ines over", "perhaps I beckon Bram over",
                     "I want to call Wren over", "I'm going to wave Juno over", "I'm about to call Tobin over", "I was thinking of calling Ines over", "let me know if I should call Bram over",
                     "whether I call Wren over is up to you", "could I wave Juno over", "would I call Tobin over", "I might call Ines over", "I'll call Bram over", "I told Jo I would call Wren over",
                     "I don't call Wren over", "I won't wave Juno over", "I never asked Tobin to come over", "I called Wren over earlier", "I called Juno over yesterday", "I waved Tobin over before",
                     "Jo said I should call Wren over", "they call Wren over", "I tell Wren to come over later", "I wave Wren over tomorrow", 'she said \u201cI call Wren over\u201d', "I asked Jo if I could wave Bram over",
                     "I wonder whether to call Ines over"]
PLAIN = ["I wave Wren over.", "I call Wren over and wait", "Call Wren over.", "call over Juno", "I beckon Tobin over", "I motion Ines over", "I ask Bram to come over", "I invite Wren to join me",
         "I tell Juno to join us", "I ask Tobin to sit with me", "Wave Ines over.", "I smile and call Bram over"]


def test_a_question_a_condition_an_intention_a_denial_or_a_report_calls_nobody():
    for t in ASKED_OR_SUPPOSED:
        assert pm.call_over_ids(t, PEOPLE) == [], f"wrongly called someone over: {t!r}"
        assert pm.act_clauses(t) == [] or "?" not in t, t
    for t in PLAIN:
        assert pm.call_over_ids(t, PEOPLE), f"missed a plain call-over: {t!r}"


def test_the_engine_is_only_given_clauses_that_state_an_act_plainly(monkeypatch):
    monkeypatch.delenv("ORWELL_ZONE_FOLLOWS_PLAYER", raising=False)
    for t in ["should I go sit with Wren?", "if I go to Wren she'll hear", "I'll go sit with Wren", "I went over to Wren yesterday", "I don't go to Wren", "I told Jo I would go to Wren"]:
        eng = FakeEngine()
        run(pm.join_conversation_before_narrator(t, "u", "m", engine=eng))
        assert eng.joins[0]["text"] is None, f"the engine was handed a non-act: {t!r}"
    for t in ["I go sit with Wren.", "I walk over to Wren", "Go to Wren.", "join Wren", "I sit with Wren"]:
        eng = FakeEngine()
        run(pm.join_conversation_before_narrator(t, "u", "m", engine=eng))
        assert eng.joins[0]["text"], f"a plain act was dropped: {t!r}"
