"""ORW-1175 (Ryne prod 11-28 02:42-03:17Z): the champagne circle. Roles only (the fixtures are the real playtest sentence SHAPES with names replaced).

Three pieces. (1) the ring count: "sixteen of you standing and sitting in one loose ring" while the engine had 7 in the living room was never checked (the pre-display check sampled 87 sentences and found 0
conflicts); a gathered-room count above the engine's room count is now a held headcount claim, in the toast stage too. After the engine's gather the room count is the whole house and the same sentence stands.
(2) during a whole-house event (the circle included) a houseguest who speaks from a room other than the event's is a conflict. (3) the circle is an event with a room, so a call into another room is caught."""
import asyncio

import pytest

from routes import chat_helpers as ch
from src import predisplay_check as pd

RING = "Glasses get pressed into hands as the room settles, the sofas full, sixteen of you standing and sitting in one loose ring around the table."
NAMES = {"living-room": "The Hearth Pit", "kitchen": "The Galley", "backyard": "The Dry Wash Deck", "hallway": "Bearing Corridor"}


def _counts(room, house=16):
    return {"room": room, "others": room - 1, "house": house, "voters": None, "asleep": None, "rooms": {}}


def test_the_ring_count_is_a_claim_and_the_engines_seven_of_sixteen_catches_it():  # 11-28 03:11:54: room=7, house=16
    claims = ch._engine_count_claims(RING)
    assert [(c.kind, c.n) for c in claims] == [("room-gathered", 16)]
    bad = ch._engine_count_mismatch(RING, _counts(7))
    assert bad is not None and bad.kind == "room-gathered" and bad.n == 16


def test_after_the_gather_the_room_is_the_whole_house_and_the_ring_stands():
    assert ch._engine_count_mismatch(RING, _counts(16)) is None


@pytest.mark.parametrize("txt", [
    "Three of you standing by the window, the rest on the sofas.",  # a subgroup, fewer than the room
    "Two of you standing close.",  # a pair is no gathering
    "One of us standing at the back.",
])
def test_a_subgroup_is_never_a_ring_claim(txt):
    assert ch._engine_count_mismatch(txt, _counts(7)) is None


def _run(coro):
    return asyncio.run(coro)


def test_the_headcount_wall_drops_the_ring_sentence_in_the_toast_stage_with_seven_in_the_room(monkeypatch):
    ent = {"stage": "toast", "inside": 16, "total": 16, "player_inside": True, "headcount": None}

    async def _ent(user):
        return ent

    async def _cnt(user):
        return _counts(7)

    monkeypatch.setattr(ch, "_live_headcount_entrance", _ent)
    monkeypatch.setattr(ch, "_live_engine_counts", _cnt)
    monkeypatch.setattr(ch, "_note_engine_count_hold", lambda *a, **k: None)
    out = _run(ch.screen_headcount_wall("u-1175", RING + " A cork pops."))
    assert "sixteen" not in out and "cork pops" in out

    async def _cnt16(user):
        return _counts(16)

    monkeypatch.setattr(ch, "_live_engine_counts", _cnt16)
    assert _run(ch.screen_headcount_wall("u-1175", RING + " A cork pops.")) == RING + " A cork pops."


def _state(kind="champagne-circle", room="living-room", present=("Mara Kell", "Juan Soto", "Stella Ray")):
    return {"whereabouts": {"room": room, "roomNames": NAMES, "present": [{"name": n} for n in present], "houseEvent": {"kind": kind, "room": room}}}


@pytest.mark.parametrize("txt,room", [
    ('Juan calls out from the Galley, "Save me a glass!"', "galley"),
    ('"Cheers," Stella says from the stairs.', "stairs"),
    ('Mara laughs, her voice drifting in from out back.', "out back"),
    ('From the landing, Juan shouts, "Wait for us!"', "landing"),
])
def test_a_houseguest_speaking_from_another_room_during_the_circle_is_caught(txt, room):
    det = pd.conflict_details(txt, _state(), zero_clocks=False)
    assert [c.fact for c in det if c.fact == pd.FACT_EVENT_SPEAKER], txt
    assert room in [c.detail.lower() for c in det if c.fact == pd.FACT_EVENT_SPEAKER][0]


@pytest.mark.parametrize("txt", [
    'Juan says, "Come on, grab a glass, the Galley has more."',  # a room word inside the quote only
    "Stella says nothing, standing by the sofa.",  # no speech verb outside quote, no other room
    'Juan, in the Hearth Pit, says "Cheers".',  # names the event room
    "Valerie leans against the wall in the Galley.",  # no speech
    'Ana says, "Juan and Stella are still out back."',  # another room only inside speech
])
def test_the_events_room_quotes_and_silence_are_never_a_speaker_conflict(txt):
    assert pd.FACT_EVENT_SPEAKER not in [c.fact for c in pd.conflict_details(txt, _state(), zero_clocks=False)]


def test_the_check_is_for_a_house_event_only_and_fails_open():
    txt = 'Juan calls out from the Galley, "Save me a glass!"'
    st = {"whereabouts": {"room": "living-room", "roomNames": NAMES, "present": [{"name": "Juan Soto"}]}}
    assert pd.conflict_details(txt, st, zero_clocks=False) == []
    assert pd.event_speaker_conflict(txt, None) is None
    assert pd.event_speaker_conflict(txt, {"houseEvent": {"kind": "champagne-circle"}}) is None


def test_a_call_into_another_room_during_the_circle_is_caught_and_the_correction_names_the_room():
    txt = "Production calls everyone to the Galley for the toast."
    det = pd.conflict_details(txt, _state(), zero_clocks=False)
    assert [c.fact for c in det] == [pd.FACT_EVENT_ROOM]
    sp = pd.Conflict(pd.FACT_EVENT_SPEAKER, "Galley")
    assert "Galley" in pd._correction_line(sp) and pd.correction_for(pd.FACT_EVENT_SPEAKER)
