"""ORW-1220 - the player's own entrance is committed on THIS turn, before the reply, so the narrator stages it (it used to be a silent commit on a later message).
The entrance dict is the shape the real engine view sends (`playerInside`, `playerPosition` 1-based, `playerJustEntered`); the old guard read a `playerEntrance` field that never exists."""
import importlib

ch = importlib.import_module("routes.chat_helpers")
al = importlib.import_module("src.agent_loop")

USER = "u-orw1220"


def _ent(index, pos, inside, **kw):
    e = {"stage": "entrances", "index": index, "total": 16, "playerPosition": pos, "playerInside": inside, "arrivedNames": [f"G{i}" for i in range(index)]}
    e.update(kw)
    return e


def _due(ent, turns=0):
    ch._PREMIERE_ENTRANCE_STAGE[ch._runway_key(USER)] = "entrances"
    al._TURNS_SINCE_PROGRESS.clear()
    al._TURNS_SINCE_PROGRESS[al._belt_key(USER)] = turns
    gs = {"phase": "premiere", "pending": None, "premiere": {"entrance": ent}}
    return ch._premiere_arrival_due(USER, gs, "hello everyone")


def test_player_slot_next_is_due_on_the_first_message():
    assert _due(_ent(11, 12, False)) is True  # 11 inside, the player is 12th: their walk-in is the next slot


def test_player_first_in_the_order_is_due_on_the_first_message():
    assert _due(_ent(0, 1, False)) is True


def test_an_ordinary_slot_before_the_player_still_rides_the_cadence():
    assert _due(_ent(5, 12, False), turns=0) is False


def test_player_entrance_is_voiced_after_one_framed_turn():
    ent = _ent(12, 12, True, playerJustEntered=True)
    ch._ENTRANCE_FRAMES.clear()
    key = ch._runway_key(USER)
    assert ch._note_entrance_frame(USER, key, "entrances", ent) is False
    assert ch._note_entrance_frame(USER, key, "entrances", ent) is True
    ch._ENTRANCE_FRAMES.clear()
