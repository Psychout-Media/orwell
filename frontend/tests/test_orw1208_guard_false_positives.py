"""ORW-1208 (children ORW-1209, ORW-1210, ORW-1211) - the reply guards deleted real, harmless text on keyword and idiom matches: 26 of 141 replies lost text in four
days (107 sentences, 5,222 characters), and most cuts left no log line naming the text.

The class fix, pinned here:
  1. a guard acts on a STRUCTURED claim (the grammar the claim needs, plus engine state: the engine phase, the call class), never on a bare keyword;
  2. its remedy is the smallest one: a clock reading is reworded in place, a pre-ceremony eviction claim loses its sentence only (the scene stays), and the next-turn
     note is neutral, never an accusation from a word match;
  3. the game-state guards stand down on the casting interview;
  4. every cut is reported to the cut ledger (guard name, removed length, reason) and the turn ends with one audit line.

The CORPUS below is the real false positives from the cards (narrator / casting-producer phrases only, no player chat), each asserting its text survives, plus the
true positives that must still be caught. `test_corpus_false_positive_rate_is_zero` replays every guard over the corpus and reports the per-guard count. Roles only;
no model calls; the engine is faked."""
import asyncio
import importlib
import logging

import pytest

chat_helpers = importlib.import_module("routes.chat_helpers")
agent_loop = importlib.import_module("src.agent_loop")
orwell_engine = importlib.import_module("src.orwell_engine")
guard_cuts = importlib.import_module("src.guard_cuts")
speaker_turns = importlib.import_module("src.speaker_turns")

USER = "u-orw1208"
CASTING_USER = "u-orw1208-casting"


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    import src.settings as st
    real = st.get_setting
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: True if k == "zero_clocks" else real(k, d))
    for u in (USER, CASTING_USER):
        chat_helpers._LAST_BEAT_SIG.pop(u, None)
        chat_helpers._DESYNC_REGROUND.pop(u, None)
        chat_helpers._SCENE_REWRITE.pop(u, None)
    agent_loop._set_casting_turn(USER, False)
    agent_loop._set_casting_turn(CASTING_USER, True)
    guard_cuts.reset()
    yield
    for u in (USER, CASTING_USER):
        chat_helpers._LAST_BEAT_SIG.pop(u, None)
        chat_helpers._DESYNC_REGROUND.pop(u, None)
        chat_helpers._SCENE_REWRITE.pop(u, None)
        agent_loop._CASTING_TURN.pop(u, None)
    guard_cuts.reset()


# ── the corpus: real false positives from ORW-1208..1211 (phrases only) ─────────────────────────────────────────────────────────────────────────────────────
# zero-clock (ORW-1209): figurative / past / hypothetical clock phrases
FP_CLOCK = (
    "Last thing. When you're standing in the kitchen at two in the morning, do you do it? And does it cost you anything?",
    "Not the version you'd tell your boss, the version you'd tell yourself at two in the morning when the phone's off.",
    "Ask me at two in the morning when the beds are gone.",
    "Because you've been awake at four in the morning with people.",
    "We talked until three in the morning last night.",
    "Ten to one she folds by Friday.",
)
# empty-room count guard (ORW-1210): a room word near "nobody" / "empty" that claims nothing about the room
FP_EMPTY = (
    "He comes in off the hallway still mid-sentence to nobody in particular.",
    "Nobody in this kitchen was going to be the one to say it, and you were.",
    "Dustin crosses the living room with an empty glass.",
    "She leans in the kitchen doorway, mug empty.",
    "He walks the hallway with that vacant stare.",
    "From the kitchen she calls that no one is in charge of dinner.",
    "In the lounge, nobody in their right mind would sit that close.",
)
# scene circuit-breaker / hard-drop rail (ORW-1211): vote words in ordinary talk on premiere night
FP_VOTE = (
    "Then the laugh gets out, one short, dry bark of it.",
    "The majority of the room is still by the door.",
    "It's unanimous, then: pizza.",
    "We came up one short on chairs.",
    "I worked nine to five for eleven years.",
    "Give it two to three days.",
    "My sister is going home to Tulsa.",
    "I was evicted from my apartment last spring.",
)

PREMIERE = {"week": 1, "phase": "premiere", "pending": None, "hoh": None, "hohName": None, "noms": [], "nomNames": [], "activeNames": ["Dre Cook", "Dominic Gee"],
            "vetoHolder": None, "vetoHolderName": None, "vetoUsed": False, "playerIsHoh": False, "playerHasVeto": False, "evicted": 0, "evictedNames": [],
            "finished": False, "playerStatus": "active", "room": "living-room", "present": []}


def _board(monkeypatch, sig):
    async def fake_capture(user=None):
        return dict(sig)
    monkeypatch.setattr(chat_helpers, "_capture_beat_signature", fake_capture)


def _whereabouts(monkeypatch, rooms):
    nearby = [{"room": r, "present": [{"id": f"n:{r}{i}", "name": "Somebody Else"} for i in range(n)]} for r, n in rooms.items()]
    wa = {"room": "living-room", "present": [], "nearby": nearby, "counts": {"room": 1, "others": 0, "house": 16, "asleep": 0}}

    async def w(user=None, search=False):
        return wa

    async def p(user=None):
        return None
    monkeypatch.setattr(orwell_engine, "whereabouts", w)
    monkeypatch.setattr(orwell_engine, "premiere_intros", p)


def _live_stream(text, owner=USER):
    """The live pipeline order for one chunk: the in-place clock correction, then the guards (`_guard_stream_chunk`)."""
    corrected, _ops = agent_loop._zero_clock_correct(owner, text)
    g, _ = _run(agent_loop._guard_stream_chunk(corrected, owner, ooc_open="", scene_broken=False, emitted_visible=True, cutaway_emitted=False))
    return g.text


# ── 1. zero-clock: a correction, never a deletion (ORW-1209) ────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text", FP_CLOCK)
def test_clock_phrase_sentence_survives_a_live_turn(text):
    out = _live_stream(text)
    keep = [w for w in text.replace("?", " ").replace(".", " ").replace(",", " ").split() if w.lower() not in ("at", "two", "three", "four", "in", "the", "morning", "until")]
    for w in keep:
        assert w in out, (w, out)
    assert not chat_helpers.sentence_states_zero_clock_time(out)


def test_the_casting_closing_question_is_untouched_on_a_casting_turn():
    text = FP_CLOCK[0]
    assert agent_loop._zero_clock_correct(CASTING_USER, text) == (text, [])
    assert _run(agent_loop._pre_emission_outcome_guard(text, CASTING_USER)) == text
    g = _run(agent_loop._emit_guarded_scene(text, CASTING_USER, scene_broken=False, emitted_visible=False, cutaway_emitted=False))
    assert g.text == text and not g.scene_broken


def test_clock_rewrite_is_logged_and_mirrored_into_the_stored_text(caplog):
    text = "The kettle clicks off. When you're standing in the kitchen at two in the morning, do you do it? The door opens."
    with caplog.at_level(logging.WARNING):
        out, ops = agent_loop._zero_clock_correct(USER, text)
    assert out == "The kettle clicks off. When you're standing in the kitchen in the early hours, do you do it? The door opens."
    stored = agent_loop._mirror_confession_replace("You walk in. " + text, ops)
    assert stored == "You walk in. " + out
    assert any("guard-cut guard=zero-clock action=rewrite" in r.getMessage() for r in caplog.records)


def test_true_positive_clock_readings_are_still_handled():
    # reworded where the part of the day is known ...
    out = _live_stream("The kettle clicks off. At 3am the house is dark. It's 11 pm. The player stays put.")
    assert "3am" not in out and "11 pm" not in out and "The kettle clicks off." in out and "the house is dark" in out
    # ... and a reading with no part of the day is still dropped by the backstop, with a log line
    with_log = []
    h = logging.Handler()
    h.emit = lambda r: with_log.append(r.getMessage())
    logging.getLogger("src.agent_loop").addHandler(h)
    try:
        out = _live_stream("The kettle clicks off. It's 6:15 and nobody is up. The player stays put.")
    finally:
        logging.getLogger("src.agent_loop").removeHandler(h)
    assert "6:15" not in out and "The player stays put." in out
    assert any("guard-cut guard=zero-clock action=drop" in m for m in with_log)


# ── 2. empty-room count guard: grammar, not co-occurrence (ORW-1210) ────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text", FP_EMPTY)
def test_idiom_is_not_an_empty_room_claim(text):
    assert chat_helpers._empty_room_claims(text) == []


def test_the_dropped_speech_survives_the_count_wall_and_the_seam(monkeypatch):
    _whereabouts(monkeypatch, {"hallway": 1, "kitchen": 2})
    para = ("@[Dominic Gee] — He comes in off the hallway still mid-sentence to nobody in particular. \"First night, no one's slept, everybody's got the same face on. "
            "That's the fun part.\" He parks himself at the end of the sofa nearest the glass doors.\n\n")
    out = _run(chat_helpers.screen_headcount_wall(USER, para))
    assert out == para
    seam = speaker_turns.TurnSeam()
    shown, _stored = agent_loop._turn_seam_apply(seam, para, out, "x" + para, USER)
    assert "nobody in particular" in shown and "He parks himself" in shown
    assert USER not in chat_helpers._DESYNC_REGROUND  # no false "RE-GROUND ON THE ROOMS"


@pytest.mark.parametrize("text,rooms", [
    ("There's nobody in the kitchen.", ("kitchen",)), ("The kitchen is empty.", ("kitchen",)), ("Nobody's in the kitchen.", ("kitchen",)),
    ("An empty living room greets you.", ("living-room",)), ("The kitchen, the living room and the dining room are all empty.", ("kitchen", "living-room", "dining-room")),
])
def test_true_empty_room_claims_are_still_claims(text, rooms):
    [c] = chat_helpers._empty_room_claims(text)
    assert c.rooms == rooms


def test_true_empty_room_claim_is_still_dropped_and_logged(monkeypatch, caplog):
    _whereabouts(monkeypatch, {"kitchen": 2})
    with caplog.at_level(logging.WARNING):
        out = _run(chat_helpers.screen_headcount_wall(USER, "The fridge hums. The kitchen is empty. You wait."))
    assert out == "The fridge hums. You wait."
    assert any("guard-cut guard=engine-count:empty action=drop chars=" in r.getMessage() for r in caplog.records)


# ── 3. vote words: a claim needs its structure (ORW-1211) ───────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text", FP_VOTE)
def test_vote_idiom_is_not_a_pre_ceremony_eviction_claim(text):
    assert chat_helpers._unbacked_outcome_absent(text, PREMIERE) is None
    assert not chat_helpers._sentence_has_chyron_covered_claim(text)
    assert not chat_helpers._sentence_has_closed_set_claim(text)


def test_the_premiere_reply_keeps_its_scene(monkeypatch):
    _board(monkeypatch, PREMIERE)
    scene = ("Then Dre catches what you said, and their mouth works for a second before the laugh gets out, one short, dry bark of it. "
             "@[Dre Cook] — \"Evening.\" They grin. The fire pit cracks.")
    assert _run(chat_helpers.screen_streamed_scene_break(USER, scene)) is None
    assert _live_stream(scene) == scene
    assert USER not in chat_helpers._DESYNC_REGROUND


@pytest.mark.parametrize("text", ["The vote is unanimous: Dre is evicted.", "Dre is evicted.", "By a vote of five to two, Dre is going home."])
def test_true_premiere_eviction_claims_are_still_caught(text):
    assert chat_helpers._unbacked_outcome_absent(text, PREMIERE)


@pytest.mark.parametrize("text", ["She comes up one vote short.", "Seven. That's the majority.", "The vote is unanimous.", "The votes are read: 5 to 3 to evict Dre."])
def test_true_vote_result_claims_are_still_claims(text):
    assert chat_helpers._sentence_has_closed_set_claim(text)
    assert chat_helpers._sentence_has_chyron_covered_claim(text)


def test_a_bare_majority_is_a_claim_in_a_vote_phase_only():
    assert chat_helpers._sentence_has_chyron_covered_claim("Nine to one.", phase="eviction")
    assert not chat_helpers._sentence_has_chyron_covered_claim("Nine to one.", phase="premiere")


def test_a_pre_ceremony_eviction_claim_loses_its_sentence_not_the_scene(monkeypatch, caplog):
    _board(monkeypatch, PREMIERE)
    scene = "The house exhales. Dre is evicted. Everyone turns to the door."
    with caplog.at_level(logging.WARNING):
        assert _run(chat_helpers.screen_streamed_scene_break(USER, scene)) is None
    kept = chat_helpers.take_scene_rewrite(USER)
    assert kept is not None and "evicted" not in kept and "The house exhales." in kept and "Everyone turns to the door." in kept
    note = " ".join(chat_helpers._DESYNC_REGROUND.get(USER) or []) if isinstance(chat_helpers._DESYNC_REGROUND.get(USER), list) else str(chat_helpers._DESYNC_REGROUND.get(USER) or "")
    assert "You asserted" not in note  # neutral, never an accusation from a word match
    assert any("guard-cut guard=scene-breaker:board-absence action=drop" in r.getMessage() for r in caplog.records)


def test_a_named_premiere_crown_still_cuts_the_scene_and_logs_it(monkeypatch, caplog):
    _board(monkeypatch, PREMIERE)
    with caplog.at_level(logging.WARNING):
        d = _run(chat_helpers.screen_streamed_scene_break(USER, "Dre wins Head of Household! Everyone erupts."))
    assert d
    msgs = [r.getMessage() for r in caplog.records]
    assert any("guard-cut guard=scene-breaker:board-absence action=cut-scene" in m for m in msgs)
    assert any("text='Dre wins Head of Household!" in m for m in msgs)


# ── 4. the cut ledger: never silent ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_every_cut_is_one_log_line_and_the_turn_ends_with_one_audit_line(caplog):
    with caplog.at_level(logging.WARNING):
        guard_cuts.record(USER, "zero-clock", "It's 6:15.", "clock reading", phrase="6:15")
        guard_cuts.record(USER, "speaker-turn-seam", "x" * 40, "rest of a turn")
        assert guard_cuts.turn_cut_chars(USER) == 50
        totals = guard_cuts.flush(USER)
    msgs = [r.getMessage() for r in caplog.records]
    assert sum("guard-cut guard=" in m for m in msgs) == 2
    assert "guard=zero-clock action=drop chars=10 reason=clock reading" in msgs[0]
    audit = [m for m in msgs if "guard-cut-audit" in m]
    assert len(audit) == 1 and "cuts=2 chars=50" in audit[0] and "zero-clock:1/10" in audit[0] and "speaker-turn-seam:1/40" in audit[0]
    assert totals["cuts"] == 2 and guard_cuts.turn_cut_chars(USER) == 0


def test_a_stage_that_removed_text_without_reporting_is_logged_unattributed(caplog):
    mk = guard_cuts.mark(USER)
    with caplog.at_level(logging.WARNING):
        guard_cuts.stage(USER, "reply-guards", "One. Two. Three.", "One. Three.", mk)
    assert any("guard-cut guard=reply-guards action=drop chars=5 reason=stage removed text without reporting the guard" in r.getMessage() for r in caplog.records)
    assert guard_cuts.flush(USER)["unattributed"] == 1


def test_the_speaker_turn_seam_reports_what_it_removes(caplog):
    seam = speaker_turns.TurnSeam()
    pre = "@[Dre Cook] — \"Evening.\" They grin. \"Sit down.\"\n\n"
    post = " They grin. \"Sit down.\"\n\n"  # an upstream guard cut the tagged head
    with caplog.at_level(logging.WARNING):
        shown, _ = agent_loop._turn_seam_apply(seam, pre, post, pre, USER)
    assert shown == ""  # ORW-1028 still drops a turn whose tagged head was cut (attribution would be lost) ...
    seam_lines = [r.getMessage() for r in caplog.records if "guard-cut guard=speaker-turn-seam" in r.getMessage()]
    assert seam_lines and sum(int(m.split("chars=")[1].split()[0]) for m in seam_lines) >= len("They grin. \"Sit down.\"")  # ... but never silently


# ── 5. the corpus replay: per-guard false-positive count, budget 0 ─────────────────────────────────────────────────────────────────────────────────────────
def _replay_counts(monkeypatch):
    _board(monkeypatch, PREMIERE)
    _whereabouts(monkeypatch, {"hallway": 1, "kitchen": 2, "living-room": 1, "lounge": 1})
    counts = {}
    counts["zero-clock (casting)"] = sum(_run(agent_loop._pre_emission_outcome_guard(t, CASTING_USER)) != t for t in FP_CLOCK)
    counts["zero-clock (live)"] = sum(chat_helpers.sentence_states_zero_clock_time(agent_loop._zero_clock_correct(USER, t)[0]) for t in FP_CLOCK)
    counts["empty-room count"] = sum(bool(chat_helpers._empty_room_claims(t)) for t in FP_EMPTY)
    counts["empty-room wall (live)"] = sum(_run(chat_helpers.screen_headcount_wall(USER, t)) != t for t in FP_EMPTY)
    counts["scene-breaker board-absence"] = sum(_unbacked(t) for t in FP_VOTE)
    counts["chyron hard-drop rail"] = sum(bool(chat_helpers._sentence_has_chyron_covered_claim(t)) for t in FP_VOTE)
    counts["closed-set gate"] = sum(bool(chat_helpers._sentence_has_closed_set_claim(t)) for t in FP_VOTE)
    return counts


def _unbacked(t):
    return bool(chat_helpers._unbacked_outcome_absent(t, PREMIERE))


def test_corpus_false_positive_rate_is_zero(monkeypatch, capsys):
    counts = _replay_counts(monkeypatch)
    sizes = {"zero-clock (casting)": len(FP_CLOCK), "zero-clock (live)": len(FP_CLOCK), "empty-room count": len(FP_EMPTY), "empty-room wall (live)": len(FP_EMPTY),
             "scene-breaker board-absence": len(FP_VOTE), "chyron hard-drop rail": len(FP_VOTE), "closed-set gate": len(FP_VOTE)}
    with capsys.disabled():
        print("\nORW-1208 corpus false positives: " + ", ".join(f"{g} {n}/{sizes[g]}" for g, n in counts.items()))
    assert all(n == 0 for n in counts.values()), counts
