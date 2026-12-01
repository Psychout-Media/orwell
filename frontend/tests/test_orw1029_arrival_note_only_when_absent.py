"""ORW-1029 (third return): an arrival the shown reply already voiced is never armed again as 'not voiced'. The framing used to re-arm the voicing note off the latest-arrival field of whatever board it
was handed, so (1) the first framing of the next turn re-armed the arrival the previous reply had voiced, and (2) the pre-release re-stamp (a board with no latest arrival) left that stale note in place.
A true case (an arrival the reply never names) is still re-grounded. Roles only, invented labels."""
import asyncio
import importlib

ch = importlib.import_module("routes.chat_helpers")
_USER = "u1029-note"
A = "Guest Alpha Role"
B = "Guest Bravo Role"


def _run(c):
    return asyncio.get_event_loop().run_until_complete(c)


def _board(name=None, index=7, player_entered=False):
    ent = {"stage": "entrances", "index": index, "total": 16}
    if name:
        ent["justArrived"] = {"id": "npc:%d" % index, "name": name}
    if player_entered:
        ent["playerEntrance"] = True
    return {"phase": "premiere", "week": 1, "beatSeq": 9, "premiere": {"entrance": ent}}


def _quiet(monkeypatch):
    sig = {"week": 1, "phase": "premiere", "pending": None, "hoh": None, "noms": [], "vetoHolder": None, "vetoUsed": False, "evicted": 0, "finished": False}
    ch._LAST_BEAT_SIG[_USER] = dict(sig)

    async def fake_capture(user=None):
        return dict(sig)
    monkeypatch.setattr(ch, "_capture_beat_signature", fake_capture)
    for d in (ch._CEREMONY_UNVOICED, ch._ARRIVALS_NAMED, ch._ARRIVALS_FRAMED, ch._PREMIERE_ENTRANCE_STAGE):
        d.clear()
    ch._DESYNC_REGROUND.pop(_USER, None)


def test_a_voiced_arrival_is_not_armed_again_on_the_next_turns_framing(monkeypatch):
    _quiet(monkeypatch)
    ch.note_premiere_turn(_USER, _board(A))
    _run(ch.record_post_turn_desync_check(_USER, f"{A} steps through the doors and waves."))
    assert _USER not in ch._DESYNC_REGROUND
    ch.note_premiere_turn(_USER, _board(A))  # next turn, first framing, still on the old board
    assert ch._desync_key(_USER) not in ch._CEREMONY_UNVOICED


def test_the_prerelease_restamp_clears_a_stale_arrival_note(monkeypatch):
    _quiet(monkeypatch)
    ch.note_premiere_turn(_USER, _board(A))
    _run(ch.record_post_turn_desync_check(_USER, f"{A} steps through the doors and waves."))
    ch.note_premiere_turn(_USER, _board(A))
    ch.note_premiere_turn(_USER, _board(None, index=8, player_entered=True))  # re-stamp after the player's own entrance was committed
    _run(ch.record_post_turn_desync_check(_USER, "The room turns toward the doors as the player walks in."))
    assert _USER not in ch._DESYNC_REGROUND


def test_an_arrival_the_reply_never_names_is_still_caught(monkeypatch):
    _quiet(monkeypatch)
    ch.note_premiere_turn(_USER, _board(A))
    _run(ch.record_post_turn_desync_check(_USER, f"{A} steps through the doors and waves."))
    ch.note_premiere_turn(_USER, _board(B, index=8))
    _run(ch.record_post_turn_desync_check(_USER, "The doors part again. Someone new stands in the light."))
    seg = ch._DESYNC_REGROUND.get(_USER) or ""
    assert "RE-GROUND ON THE CEREMONY" in seg and B in seg


def test_scripted_premiere_with_a_stub_narrator_has_zero_unvoiced_warnings(monkeypatch):
    """Walk several turns: each turn the pre-release (stubbed engine) commits the next arrival before the narrator, the stub narrator voices exactly the arrival the framing hands it."""
    _quiet(monkeypatch)
    names = [f"Guest{chr(65 + i)} Role{chr(65 + i)}" for i in range(6)]
    board = {"n": 0}
    committed, replies = [], []

    for turn in range(6):
        cur = _board(names[board["n"] - 1] if board["n"] else None, index=max(board["n"], 1))
        ch.note_premiere_turn(_USER, cur)  # first framing
        board["n"] += 1  # pre-release commit
        committed.append(names[board["n"] - 1])
        fresh = _board(names[board["n"] - 1], index=board["n"])
        ch.note_premiere_turn(_USER, fresh)  # re-stamp on the new board
        handed = [fresh["premiere"]["entrance"]["justArrived"]["name"]]  # what the prompt gives the stub narrator
        reply = " ".join(f"{n} walks in." for n in handed)
        replies.append(reply)
        _run(ch.record_post_turn_desync_check(_USER, reply))
    assert _USER not in ch._DESYNC_REGROUND
    for n, r in zip(committed, replies):
        assert n in r, "every committed entrance is in the reply that commits it"
