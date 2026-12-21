"""ORW-510: the front-end half of the live narration-use record relays the visible narration, nothing else, and fails soft."""
import asyncio
import logging

from src import orwell_narration_use as nu

LONG = "You walk into the kitchen. Someone tucks her hair behind an ear. The house hums quietly around you."


def test_capture_relays_exactly_the_text_and_logs_the_season_line(caplog):
    sent = []

    async def write(text):
        sent.append(text)
        return {"recorded": True, "sentences": 3, "seasonLine": "[narration-repetition] season line: turns=1 sentences=3"}

    with caplog.at_level(logging.INFO):
        out = asyncio.run(nu.capture("  " + LONG + "  ", write))
    assert sent == [LONG]
    assert out and out.startswith("[narration-repetition] season line:")
    assert any("[narration-repetition] season line" in r.message for r in caplog.records)


def test_capture_cuts_to_the_engine_bound_and_skips_one_liners():
    sent = []

    async def write(text):
        sent.append(text)
        return {"recorded": False, "reason": "off"}

    assert asyncio.run(nu.capture("Ok.", write)) is None and sent == []
    assert asyncio.run(nu.capture("word. " * 5000, write)) is None
    assert len(sent[0]) == nu.MAX_TEXT_CHARS


def test_capture_is_quiet_when_the_engine_refuses():
    async def write(text):
        return {"recorded": False, "reason": "no-game"}

    assert asyncio.run(nu.capture(LONG, write)) is None


def test_after_turn_never_raises(monkeypatch):
    import src.orwell_engine as oe

    async def boom(text, user=None):
        raise RuntimeError("engine down")

    monkeypatch.setattr(oe, "record_narration_use", boom)
    monkeypatch.setattr("src.orwell_show_brief.show_brief_enabled", lambda: True)
    assert asyncio.run(nu.after_turn(LONG, "u510")) is None


def test_after_turn_is_off_with_the_brief(monkeypatch):
    import src.orwell_engine as oe
    called = []

    async def rec(text, user=None):
        called.append(text)
        return {"recorded": True}

    monkeypatch.setattr(oe, "record_narration_use", rec)
    monkeypatch.setattr("src.orwell_show_brief.show_brief_enabled", lambda: False)
    assert asyncio.run(nu.after_turn(LONG, "u510")) is None and called == []


# ORW-735: the cause references travel with the record step; a spoken line is read by the cast speaker guard's head parser.
ITEMS = [{"id": "r1", "name": "Alex Roe", "ref": "abc123"}, {"id": "r2", "name": "Sam Poe", "ref": "def456"}]


def test_spoken_ids_needs_a_speaker_turn_with_a_quoted_line():
    spoken = "\n".join(['@[Alex Roe] - "It did not go how I hoped." She looks away.', "Sam Poe watches the door and says nothing.", 'You say, "Are you all right, Sam?"'])
    assert nu.spoken_ids(spoken, ITEMS) == ["r1"]
    assert nu.spoken_ids("Alex Roe stirs the pot. Sam Poe nods.", ITEMS) == []
    assert nu.spoken_ids('@[Host] - "Welcome back."', ITEMS) == []


def _rec(monkeypatch):
    import src.orwell_engine as oe
    sent = []

    async def rec(text, user=None, **kw):
        sent.append(kw)
        return {"recorded": True}

    monkeypatch.setattr(oe, "record_narration_use", rec)
    monkeypatch.setattr("src.orwell_show_brief.show_brief_enabled", lambda: True)
    return sent


REPLY = LONG + chr(10) + '@[Alex Roe] - "It did not go how I hoped."'
OTHER = [{"id": "r1", "name": "Alex Roe", "ref": "zzz999"}]


def test_after_turn_sends_references_and_speakers_only_when_the_facts_carried_a_cause(monkeypatch):
    sent = _rec(monkeypatch)
    nu.stash_refs("u735", {"moodCauseRefs": ITEMS}, "s1", "m1")
    asyncio.run(nu.after_turn(REPLY, "u735", "s1", "m1"))
    assert sent[-1] == {"mood_causes": {"r1": "abc123", "r2": "def456"}, "spoke": ["r1"]}
    asyncio.run(nu.after_turn(REPLY, "u735", "s1", "m1"))  # one-shot: nothing is left for a second record
    assert sent[-1] == {}
    nu.stash_refs("u735", {"moodCauseRefs": ITEMS}, "s1", "m2")
    nu.stash_refs("u735", {}, "s1", "m2")  # a turn that carried none clears it
    asyncio.run(nu.after_turn(REPLY, "u735", "s1", "m2"))
    assert sent[-1] == {}


def test_two_overlapping_turns_each_use_their_own_references(monkeypatch):
    sent = _rec(monkeypatch)
    nu.stash_refs("u735", {"moodCauseRefs": ITEMS}, "s1", "mA")  # window one frames its turn
    nu.stash_refs("u735", {"moodCauseRefs": OTHER}, "s2", "mB")  # window two frames its turn before one finishes
    asyncio.run(nu.after_turn(REPLY, "u735", "s1", "mA"))
    assert sent[-1]["mood_causes"] == {"r1": "abc123", "r2": "def456"}
    asyncio.run(nu.after_turn(REPLY, "u735", "s2", "mB"))
    assert sent[-1]["mood_causes"] == {"r1": "zzz999"}


def test_a_missing_or_different_key_finds_nothing(monkeypatch):
    sent = _rec(monkeypatch)
    nu.stash_refs("u735", {"moodCauseRefs": ITEMS}, "s1", "mC")
    asyncio.run(nu.after_turn(REPLY, "u735"))  # an old caller: no session, no message id
    asyncio.run(nu.after_turn(REPLY, "u735", "s1", None))
    asyncio.run(nu.after_turn(REPLY, "u735", "s9", "mC"))  # another session
    asyncio.run(nu.after_turn(REPLY, "u735", "s1", "mOther"))
    assert sent == [{}, {}, {}, {}]
    nu.stash_refs("u735", {"moodCauseRefs": ITEMS}, "s1", None)  # nothing is kept without a message id
    asyncio.run(nu.after_turn(REPLY, "u735", "s1", None))
    assert sent[-1] == {}


def test_a_regenerated_turn_does_not_attach_the_old_references(monkeypatch):
    sent = _rec(monkeypatch)
    nu.stash_refs("u735", {"moodCauseRefs": ITEMS}, "s1", "mR")  # first framing of the turn
    nu.stash_refs("u735", {"moodCauseRefs": OTHER}, "s1", "mR")  # regenerate: the same turn frames again with fresh facts
    asyncio.run(nu.after_turn(REPLY, "u735", "s1", "mR"))
    assert sent[-1]["mood_causes"] == {"r1": "zzz999"}
    nu.stash_refs("u735", {"moodCauseRefs": ITEMS}, "s1", "mR2")
    nu.stash_refs("u735", None, "s1", "mR2")  # the regenerate's framing failed: the old references are cleared, not reused
    asyncio.run(nu.after_turn(REPLY, "u735", "s1", "mR2"))
    assert sent[-1] == {}


def test_an_errored_turn_leaves_nothing_for_the_next_one(monkeypatch):
    sent = _rec(monkeypatch)
    nu.stash_refs("u735", {"moodCauseRefs": ITEMS}, "s1", "mErr")  # framed, then the turn errored before its record step
    asyncio.run(nu.after_turn(REPLY, "u735", "s1", "mNext"))  # the next turn's record step
    assert sent[-1] == {}
    for n in range(40):  # an unconsumed entry never piles up
        nu.stash_refs("u735", {"moodCauseRefs": ITEMS}, "s1", f"mx{n}")
    assert len(nu._REFS) <= nu._REFS_MAX
