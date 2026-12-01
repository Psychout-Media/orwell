"""ORW-1220: the web tier's due-arrival check read `playerEntrance`, a field the engine never sends on its view (it sends `playerJustEntered`), so the player's own slot was released like any
houseguest's, silently, and the reply never staged it. The player's slot must be committed BEFORE the first reply (so the narrator sees `playerJustEntered`), and once the latest entrant IS
the player the next arrival is not released on the same turn. Roles only; invented labels."""
import importlib

import pytest

ch = importlib.import_module("routes.chat_helpers")
al = importlib.import_module("src.agent_loop")

USER = "u-orw1220"


@pytest.fixture(autouse=True)
def _clean():
    stores = [ch._PREMIERE_ENTRANCE_STAGE, al._TURNS_SINCE_PROGRESS, ch._PRE_RESOLVED_ADVANCE]
    for d in stores:
        d.clear()
    yield
    for d in stores:
        d.clear()


def _due(ent, msg="I look around the room"):
    state = {"phase": "premiere", "pending": None, "premiere": {"entrance": ent}}
    ch.note_premiere_turn(USER, state)
    return ch._premiere_arrival_due(USER, state, msg)


def test_player_slot_next_is_released_on_the_first_message():
    # five inside, the player (position 6, 1-based) is outside and is the next slot
    assert _due({"stage": "entrances", "index": 5, "total": 16, "playerPosition": 6, "playerInside": False}) is True


def test_slot_before_the_player_slot_still_waits_for_the_cadence():
    assert _due({"stage": "entrances", "index": 3, "total": 16, "playerPosition": 6, "playerInside": False}) is False


def test_right_after_the_player_walked_in_nothing_more_is_released_that_turn():
    # the engine's real field: playerJustEntered (never playerEntrance)
    assert _due({"stage": "entrances", "index": 6, "total": 16, "playerPosition": 6, "playerInside": True, "playerJustEntered": True}) is False
