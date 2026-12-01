"""ORW-1130 / ORW-1129 / ORW-1132 - Ryne's prod premiere, 2026-11-28 (session 9faff772).
ORW-1130: one reply voiced 14 toasts while the engine had released two, and every later message re-released the next pair, which toasted again. Who toasted is a game fact the engine decides: it releases ONE speaker
a turn and records them in its own persisted done list at the release. Nothing a reply says (a houseguest raising a glass to the speaker) can mark anyone else as having toasted, so the web tier keeps no memory of it.
ORW-1129: the player's own slot is released alone; once a reply has invited it, the player's next message is their toast (or their pass) and the circle moves on.
ORW-1132: the circle closed silently and the house drifted off; the close now carries the host's call that opens the bedrooms. Roles only; no model."""
import asyncio
import importlib

import pytest

ch = importlib.import_module("routes.chat_helpers")
al = importlib.import_module("src.agent_loop")
oe = importlib.import_module("src.orwell_engine")

USER = "u-orw1130"


@pytest.fixture(autouse=True)
def _clean():
    stores = [ch._ARRIVALS_NAMED, ch._ARRIVALS_FRAMED, ch._ARRIVAL_VOICE_HOLDS, ch._SCHEDULE_STEER, ch._CEREMONY_UNVOICED, ch._PREMIERE_ENTRANCE_STAGE, ch._PRE_RESOLVED_ADVANCE,
              al._TURNS_SINCE_PROGRESS, ch._PREMIERE_RELEASED_THIS_TURN, ch._TOAST_BATCH_NAMED, ch._PREMIERE_TOAST_SPEAKERS, ch._ENTRANCE_FRAMES, oe._ENTRANCE_VOICED]
    for d in stores:
        d.clear()
    yield
    for d in stores:
        d.clear()


# Invented names. The released speaker toasts; the others react with a raised glass and a short quotation (the shape the prompt asks the narrator for).
REPLY = "\n\n".join([
    '@[Alpha Stone] raises his glass. "Alpha. Anchorage. Here is to a house with good locks."',
    '@[Sam Lee] laughs and raises her glass. "To Stella, who clearly practiced that one!"',
    '@[Jo Park] raises a glass. "Amazing toast, Alpha, really."',
    'Sipping, @[Bravo Reyes] mutters: "I need another drink before my turn."',
])


def test_a_reply_records_no_toast_so_a_reacting_houseguest_is_never_marked_as_having_toasted():
    key = ch._runway_key(USER)
    ch._PREMIERE_ENTRANCE_STAGE[key] = "toast"
    ch.note_premiere_narration(USER, REPLY)
    assert not hasattr(ch, "_TOAST_VOICED") and not hasattr(ch, "toasts_voiced_in")  # the engine's own done list is the single record


def test_the_players_own_slot_counts_as_voiced_once_a_reply_has_invited_it():
    key = ch._runway_key(USER)
    ent = {"stage": "toast", "speakers": [{"id": "me", "name": "Player", "isPlayer": True}], "toastRemaining": 3}
    assert ch._note_entrance_frame(USER, key, "toast", ent) is False  # the invitation turn
    assert ch._note_entrance_frame(USER, key, "toast", ent) is True   # the player's next message: their toast, the circle moves on


def _board(entrance):
    return {"phase": "premiere", "pending": None, "premiere": {"entrance": entrance}}


def test_the_release_hands_the_engine_no_caller_made_toast_list(monkeypatch):
    seen = {}

    async def advance_game(**kw):
        seen.update(kw)
        return {"event": {"beat": "premiere-toast", "detail": {"speakers": [{"id": "x", "name": "Golf Ames"}]}}}

    after = _board({"stage": "toast", "index": 16, "total": 16, "speakers": [{"id": "x", "name": "Golf Ames"}], "toastRemaining": 2})

    async def fetch(user, retry=False):
        return after

    monkeypatch.setattr(oe, "advance_game", advance_game)
    monkeypatch.setattr(ch, "_fetch_game_state", fetch)
    before = _board({"stage": "toast", "index": 16, "total": 16})  # no batch on the board yet: the release is due
    ch.note_premiere_turn(USER, before)
    ch.note_premiere_narration(USER, REPLY)
    asyncio.run(ch.maybe_release_premiere_arrival(USER, before, retry=False, player_msg="cheers everyone"))
    assert "toast_voiced" not in seen


def test_the_close_carries_the_hosts_call_that_opens_the_bedrooms(monkeypatch):
    async def advance_game(**kw):
        return {"event": {"beat": "premiere-toast", "content": "The champagne toast ends", "detail": {"speakers": [], "closed": True}}}

    async def fetch(user, retry=False):
        return _board({"stage": "done", "index": 16, "total": 16})

    monkeypatch.setattr(oe, "advance_game", advance_game)
    monkeypatch.setattr(ch, "_fetch_game_state", fetch)
    key = ch._runway_key(USER)
    before = _board({"stage": "toast", "index": 16, "total": 16})
    ch.note_premiere_turn(USER, before)
    asyncio.run(ch.maybe_release_premiere_arrival(USER, before, retry=False, player_msg="it's a date"))
    steer = ch._SCHEDULE_STEER.get(key, "")
    assert "THE CHAMPAGNE CIRCLE HAS JUST CLOSED" in steer
    assert "bedrooms are open" in steer


def test_a_stale_already_voiced_line_is_not_kept_beside_the_new_batch(monkeypatch):
    """The first framing of a turn is read off the OLD board; if it said 'the batch is already voiced', that line must go when the release replaces the batch."""
    async def advance_game(**kw):
        return {"event": {"beat": "premiere-toast", "detail": {"speakers": [{"id": "x", "name": "Golf Ames"}]}}}

    after = _board({"stage": "toast", "index": 16, "total": 16, "speakers": [{"id": "x", "name": "Golf Ames"}], "toastRemaining": 2})

    async def fetch(user, retry=False):
        return after

    monkeypatch.setattr(oe, "advance_game", advance_game)
    monkeypatch.setattr(ch, "_fetch_game_state", fetch)
    key = ch._runway_key(USER)
    before = _board({"stage": "toast", "index": 16, "total": 16})
    ch.note_premiere_turn(USER, before)
    ch._SCHEDULE_STEER[key] = "THE TOAST BATCH HAS ALREADY BEEN VOICED (engine truth): Alpha Stone have already given their toasts and introduced themselves to the house. The next batch is not committed yet: never voice or name a further speaker."
    asyncio.run(ch.maybe_release_premiere_arrival(USER, before, retry=False, player_msg="cheers everyone"))
    assert "ALREADY BEEN VOICED" not in ch._SCHEDULE_STEER.get(key, "")
