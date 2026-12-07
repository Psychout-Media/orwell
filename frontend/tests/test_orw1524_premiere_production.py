"""ORW-1524 (Ryne 2026-12-06): production brings the premiere arrivals in and calls the circle on the engine's game clock.

The web tier never releases, nudges or forces one, whatever the player says. Roles only."""
from routes import chat_helpers as ch


def _board(paced=True, stage="entrances", **extra):
    ent = {"stage": stage, "index": 5, "total": 16, "playerPosition": 2, "playerInside": True, "arrivedNames": [], **extra}
    if paced:
        ent["productionPaced"] = True
    return {"phase": "premiere", "premiere": {"entrance": ent}}


def test_a_next_or_a_lull_never_releases_a_production_paced_arrival():
    user = "orw1524-next"
    board = _board()
    ch.note_premiere_turn(user, board)
    for said in ("next", "who's next?", "I'll wait for everyone to arrive", "ok", ""):
        assert ch._premiere_arrival_due(user, board, said) is False
    assert ch.premiere_production_paced(user) is True
    assert ch.premiere_arrival_held_by_schedule(user) is True


def test_the_circle_is_not_the_players_to_call():
    user = "orw1524-tour"
    ch.note_premiere_turn(user, _board(tour={"open": True, "everyoneIn": True}))
    assert ch.premiere_production_paced(user) is True
    assert ch.premiere_arrival_held_by_schedule(user) is True


def test_the_toast_is_not_held_by_production_timing():
    user = "orw1524-toast"
    ch.note_premiere_turn(user, _board(paced=False, stage="toast"))
    assert ch.premiere_production_paced(user) is False


def test_a_game_without_the_production_clock_keeps_the_old_pacing():
    user = "orw1524-old"
    ch.note_premiere_turn(user, _board(paced=False))
    assert ch.premiere_production_paced(user) is False


def test_the_narrator_is_told_why_nothing_advanced():
    res = {"held": {"next": "premiere-arrival", "minutesUntil": 5, "reason": "schedule"}}
    assert ch.engine_held_is_schedule(res)
    note = ch.engine_held_note(res["held"])
    assert "its own timing" in note and "5" not in note
