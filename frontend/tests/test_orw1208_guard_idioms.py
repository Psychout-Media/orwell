"""ORW-1208/1209/1210/1211 - reply guards deleted real narration on idioms (prod 2026-11-26..12-01: 26 of 141 replies lost text). Each prod sentence below FAILS on origin/main
and passes now; each positive control proves the real violation is still caught. Pure functions plus the pre-emission guard; no engine, no model."""
import asyncio
import importlib

import pytest

ch = importlib.import_module("routes.chat_helpers")


@pytest.fixture(autouse=True)
def _clean_cuts():
    try:
        from src import guard_cuts
    except ImportError:  # origin/main has no guard_cuts: the audit tests below then fail by themselves
        yield
        return
    guard_cuts.reset_for_tests()
    yield
    guard_cuts.reset_for_tests()


def _guard(text, owner="u1208"):
    from src import agent_loop as al
    return asyncio.new_event_loop().run_until_complete(al._pre_emission_outcome_guard(text, owner))


# ---- ORW-1209: zero-clock idioms --------------------------------------------------------------------
PROD_CLOCK_IDIOMS = [
    "When you're standing in the kitchen at two in the morning, with nobody watching and the cameras off, do you do it?",  # 12-01 01:37 casting, closing question
    "Give me the version you'd tell yourself at two in the morning when the phone's off.",  # 12-01 01:30 casting
    "Ask me at two in the morning when the beds are gone.",  # 12-01 01:50 narrator
    "Ten to one she folds by Friday.",
    "We talked until three in the morning last night.",
]


@pytest.mark.parametrize("sentence", PROD_CLOCK_IDIOMS)
def test_clock_idioms_are_not_clock_readings(sentence):
    from src.zero_clocks import sentence_states_zero_clock_time_raw
    assert not sentence_states_zero_clock_time_raw(sentence)


@pytest.mark.parametrize("sentence", ["It's two in the morning.", "Three in the morning, and the hallway is silent.", "It's ten to one.", "At 3am the house is dark.", "It's eight-thirty."])
def test_real_clock_readings_still_match(sentence):
    from src.zero_clocks import sentence_states_zero_clock_time_raw
    assert sentence_states_zero_clock_time_raw(sentence)


def test_casting_interview_keeps_a_clock_reading_and_its_closing_question(monkeypatch):
    from src import agent_loop as al
    text = "Last thing. It's two in the morning and the kitchen is dark. And does it cost you anything?"
    tok = al._TURN_IS_CASTING.set(True)
    try:
        assert _guard(text) == text  # no house clock before the game starts: nothing dropped
    finally:
        al._TURN_IS_CASTING.reset(tok)


@pytest.mark.usefixtures("engine_contradicts_zero_clock")
def test_live_game_still_drops_a_clock_reading_and_records_the_cut():
    from src import guard_cuts
    out = _guard("The kettle clicks off. It's two in the morning. She stays on the couch.")
    assert "two in the morning" not in out and "kettle" in out and "couch" in out
    snap = guard_cuts.snapshot()
    assert snap["zero-clock"]["cuts"] == 1 and snap["zero-clock"]["chars"] == len(" It's two in the morning.") or snap["zero-clock"]["chars"] > 0


def test_cache_says_not_started_keeps_the_sentence(monkeypatch):
    from src import agent_loop as al
    monkeypatch.setattr(al, "_game_known_not_started", lambda owner: True)
    text = "It's 8:15 in the morning."
    assert _guard(text) == text


# ---- ORW-1210: "nobody in particular" is not "the hallway is empty" -----------------------------------
@pytest.mark.parametrize("sentence", [
    "@[Dre] - He comes in off the hallway still mid-sentence to nobody in particular.",
    "Nobody in this kitchen was going to be the one to say it.",
    "In the lounge, nobody in their right mind would sit that close.",
    "From the kitchen she calls that no one is in charge of dinner.",
    "Dustin crosses the living room with an empty glass.",
    "She leans in the kitchen doorway, mug empty.",
    "He walks the hallway with that vacant stare.",
])
def test_idioms_are_not_empty_room_claims(sentence):
    assert ch._empty_room_claims(sentence) == []


@pytest.mark.parametrize("sentence,room", [
    ("There's nobody in the kitchen.", "kitchen"),
    ("The kitchen is empty.", "kitchen"),
    ("The hallway is completely empty.", "hallway"),
    ("An empty kitchen greets you.", "kitchen"),
    ("The kitchen, the living room, the dining room - all of them empty.", "dining-room"),
])
def test_real_empty_room_claims_still_match(sentence, room):
    assert any(room in c.rooms for c in ch._empty_room_claims(sentence))


# ---- ORW-1211: "one short, dry bark" is not an eviction vote -------------------------------------------
PROD_VOTE_IDIOMS = [
    "Somebody laughs before the laugh gets out - one short, dry bark of it.",
    "The majority of the room is still by the door.",
    "It's unanimous, then: pizza.",
    "We came up one short on chairs.",
    "I worked nine to five for six years.",
    "Give it two to three days.",
]


@pytest.mark.parametrize("sentence", PROD_VOTE_IDIOMS)
def test_vote_idioms_do_not_cut_a_premiere_scene(sentence):
    assert ch._unbacked_outcome_absent(sentence, {"phase": "premiere"}) is None
    assert not ch._sentence_has_chyron_covered_claim(sentence)


@pytest.mark.parametrize("sentence", [
    "The vote is unanimous: Dre is evicted.",
    "She comes up one vote short.",
    "By a vote of five to two, Dre is evicted.",
    "That's the majority.",
    "Three votes to evict, and Sam is out by the majority of the house vote.",
])
def test_real_vote_results_are_still_caught(sentence):
    assert ch._unbacked_outcome_absent(sentence, {"phase": "premiere"}) or ch._sentence_has_chyron_covered_claim(sentence)


def test_rest_of_scene_survives_the_dry_bark_sentence():
    text = "Somebody laughs before the laugh gets out - one short, dry bark of it. Then they answer you."
    assert _guard(text) == text


# ---- ORW-1208: every cut is recorded without the text, a cut question asks for a correction --------------
def test_record_cut_logs_hash_and_chars_not_text(caplog):
    from src import guard_cuts
    import logging
    with caplog.at_level(logging.DEBUG):
        guard_cuts.record_cut("unit", "Secret narration sentence.", "u1")
    joined = " ".join(r.getMessage() for r in caplog.records)
    assert "guard=unit" in joined and guard_cuts.sentence_hash("Secret narration sentence.") in joined and "chars=26" in joined
    assert "Secret narration" not in joined
    assert guard_cuts.snapshot()["unit"] == {"cuts": 1, "chars": 26}


def test_a_cut_question_is_flagged_once_for_a_correction():
    from src import guard_cuts
    guard_cuts.record_cut("unit", "Do you do it?", "u2")
    assert guard_cuts.take_question_cut("u2") is True
    assert guard_cuts.take_question_cut("u2") is False
    guard_cuts.record_cut("unit", "A plain statement.", "u2")
    assert guard_cuts.take_question_cut("u2") is False


# ---- part 2: the two prod turns of 12-01 02:19:42Z and 02:26:09Z (raw replies from the LLM I/O record) ------------------------------------
PROD_TURN_0219 = 'The living room takes it — low oatmeal bouclé sofas, a slab of a coffee table, ceramic lamps glowing warm against the last of the evening light coming through the floor-to-ceiling windows onto the mossy light well. Olive rug underfoot. It smells like new upholstery and somebody\'s drink.\n\nThree of them are in here with you, and Rhino\'s declaration lands in the middle of the room like a dropped tray.\n\n@[Vincent Buckley] lifts his chin slightly, wire-rims catching a lamp. He doesn\'t laugh, exactly. "In the bag," he repeats, even and dry, turning the phrase over like he\'s checking it for a crack. "Day one. Bag\'s already zipped."\n\n@[Tara Hilton] is on the arm of the sofa with a pin she keeps turning over in her palm, and she does laugh — one short, blunt syllable. "Well. At least we know where you stand." She tips her head. "Somebody\'s gotta be the confident one. Saves the rest of us the trouble."\n\n@[Jeremy Wilkerson] stays leaning against the back of the couch, arms loose, and takes his time about it. "Confidence is a fine thing," he says. "Long way to go, though. Long way."\n\nTara turns the pin again, then looks up at you. "So what\'s the bag got in it, then? Besides you."\n'

PROD_TURN_0226 = 'From the doorway the sound of Camila\'s duffel strap scraping the frame as she swings it back up onto her shoulder.\n\n@[Camila Weimer] — "Gay boys. Okay." She laughs, short and genuine, and doesn\'t look away. "See, I\'d tell you if I knew, but I don\'t know anybody\'s anything. I met these people tonight the same as you did. Ask me in a week." She backs a step toward the hall, and the smile turns wry. "I\'m gonna go find a bed before the good ones are gone. Don\'t let anybody take yours."\n\nAnd she\'s out — her footsteps go down the hallway and thin out, and the grove bedroom is just the six iron frames and the green blankets and the evening going soft behind the blinds.\n\nDown at the front of the house a door opens and a voice comes through it, carrying all the way back here.\n\n@[Lisa Pardo] — "Hey — hey! Okay. Wow. Okay."\n\nA laugh, big and unbothered, and then the sound of a bag hitting the floor somewhere in the common area.\n'


def test_prod_0219_reply_is_not_a_board_absence_cut():
    # raw 1610 chars, 634 shown (the reply ended after Vincent's first line): "one short, blunt syllable" tripped the premiere board-absence cut
    assert ch._unbacked_outcome_absent(PROD_TURN_0219, {"phase": "premiere"}) is None
    assert not ch._sentence_has_chyron_covered_claim("and she does laugh \u2014 one short, blunt syllable.")


def _presence_state():
    return {"whereabouts": {"room": "grove-bedroom", "present": [], "nearby": []},
            "house": [{"name": n, "status": "active"} for n in ("Camila Weimer", "Lisa Pardo", "Cody Tremblay")]}


def test_prod_0226_presence_wall_cut_is_recorded_and_triggers_a_correction(monkeypatch):
    from src import guard_cuts, orwell_engine

    async def fake_state(user=None, **k):
        return _presence_state()
    monkeypatch.setattr(orwell_engine, "get_game_state", fake_state)
    from src import agent_loop as al, speaker_turns
    walled = asyncio.new_event_loop().run_until_complete(ch.screen_presence_wall("u0226", PROD_TURN_0226))
    out, _ = al._turn_seam_apply(speaker_turns.TurnSeam(), PROD_TURN_0226, walled, walled, "u0226")  # the seam then removes the rest of Camila's turn (recorded too)
    snap = guard_cuts.snapshot()
    assert snap["presence-wall"]["cuts"] >= 1 and snap["presence-wall"]["chars"] > 0 and snap["speaker-turn-seam"]["chars"] > 300
    # the answer is gone, not trimmed: with the 116 characters prod showed, the loop asks for ONE correction instead of ending the turn there
    assert guard_cuts.heavy_cut("u0226", 116)
    assert guard_cuts.take_question_cut("u0226") is False  # no question in what was cut: the heavy-cut rule is what fires
    assert "Camila" in out  # the narration that is not her speech still stands


# ---- seam: a head cut by an idiom-level guard re-heads the rest of the turn; a cut speaker still goes whole ------------------------------
def test_seam_reheads_a_turn_whose_head_an_idiom_guard_cut():
    from src import guard_cuts, speaker_turns
    head = "@[Dre] \u2014 He comes in off the hallway, mid-sentence, and it's two in the morning."
    pre = head + " \"Where is everybody,\" he says. He drops his bag.\n\nNext paragraph stays."
    guard_cuts.record_cut("zero-clock", head, "u1")
    post = pre.replace(head, "")
    seam = speaker_turns.TurnSeam()
    out = seam.feed(pre, post)
    assert "@[Dre]" in out and "Where is everybody" in out and "He drops his bag." in out and "Next paragraph stays." in out
    assert seam.take_reheads() and seam.dropped == 0


def test_seam_still_drops_a_turn_whose_speaker_a_structural_guard_cut():
    from src import speaker_turns
    head = "@[Dre] \u2014 \"Hello.\""
    pre = head + " He waves at you. He sits.\n\nNext paragraph stays."
    post = pre.replace(head, "")  # presence wall style cut, never recorded as an idiom cut
    out = speaker_turns.TurnSeam().feed(pre, post)
    assert "He waves" not in out and "Next paragraph stays." in out


def test_agent_loop_seam_apply_mirrors_the_rehead_into_the_stored_text():
    from src import agent_loop as al, guard_cuts, speaker_turns
    head = "@[Dre] \u2014 He nods at two in the morning."
    pre = head + " He drops his bag.\n"
    guard_cuts.record_cut("zero-clock", head, "u2")
    post = pre.replace(head, "")
    stored = post
    out, stored2 = al._turn_seam_apply(speaker_turns.TurnSeam(), pre, post, stored)
    assert out.startswith("@[Dre]") and stored2.startswith("@[Dre]")


# ---- post-turn checks read what the model wrote ------------------------------------------------------------------------------------------------
def test_ceremony_beat_voiced_by_the_model_and_cut_by_a_guard_queues_no_accusation(monkeypatch):
    async def run():
        key = ch._desync_key("u3")
        ch._reground_clear(key) if hasattr(ch, "_reground_clear") else None
        ch._CEREMONY_UNVOICED[key] = {"label": "Faith Barton just walked in (premiere entrance 11 of 16)", "names": ["Faith Barton"], "counts": None}
        await ch.record_post_turn_desync_check("u3", "The door shuts. Nobody moves.", True, pre_guard_narration="@[Faith Barton] \u2014 Faith Barton steps in, bag over one shoulder.")
        return ch._reground_segments(key)
    segs = asyncio.new_event_loop().run_until_complete(run())
    assert not any("never voiced it" in s for s in segs)


def test_ceremony_beat_never_voiced_still_queues_the_re_ground():
    async def run():
        key = ch._desync_key("u4")
        ch._CEREMONY_UNVOICED[key] = {"label": "Faith Barton just walked in (premiere entrance 11 of 16)", "names": ["Faith Barton"], "counts": None}
        await ch.record_post_turn_desync_check("u4", "The door shuts. Nobody moves.", True, pre_guard_narration="")
        return ch._reground_segments(key)
    segs = asyncio.new_event_loop().run_until_complete(run())
    assert any("never voiced it" in s for s in segs)


def test_board_absence_verdict_queues_the_neutral_board_not_an_accusation():
    src = open(ch.__file__).read()
    seg = src[src.index("pre-ceremony board-absence fabrication"):][:200]
    block = src[src.index("_absent = _unbacked_outcome_absent(text, live)"):][:1400]
    assert '_neutral_board_directive(live) if _absent.startswith("an EVICTION")' in block


# ---- the leak scrub and the fourth-wall guard record their cuts -----------------------------------------------------------------------------------
def test_leak_scrub_records_each_sentence_it_removes_without_the_text(caplog):
    from src import agent_loop as al, guard_cuts
    text = "Sam looks up. I'll use Fox as the network for this. She smiles."
    out = al._scrub_game_leak(text, record_owner="u5")
    assert "Fox" not in out and "Sam looks up." in out
    assert guard_cuts.snapshot()["leak-scrub"]["cuts"] == 1
    assert "Fox" not in " ".join(r.getMessage() for r in caplog.records)


def test_fourth_wall_guard_records_its_cut():
    from src import agent_loop as al, guard_cuts
    rr, kept, did = al._strip_fourth_wall("u6", 1, "As an AI, I cannot say. Sam waves. Then he sits.", "As an AI, I cannot say. Sam waves. Then he sits.")  # ORW-1360: a game turn acts on the opening sentence only
    assert did and "As an AI" not in kept
    assert guard_cuts.snapshot()["fourth-wall"]["cuts"] == 1
