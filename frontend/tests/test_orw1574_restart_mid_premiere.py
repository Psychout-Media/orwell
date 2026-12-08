"""ORW-1574: a restart in the middle of the premiere repeats no entrance and drops none. The record of what the player was shown was process memory only. Roles only."""
import pytest

from routes import chat_helpers as ch
from src import premiere_shown

U = "u-1574"


def state(arrived, just, stage="entrances", phase="premiere"):
    return {"started": True, "phase": phase, "premiere": {"entrance": {"stage": stage, "arrivedNames": arrived, "playerPosition": 1, "index": len(arrived) + 1, "total": 16,
                                                                     "justArrived": {"name": just} if just else None}}}


def restart():
    """What a new process holds: nothing in memory."""
    ch._PREMIERE_RESTORED.clear()
    for d in (ch._ARRIVALS_NAMED, ch._ARRIVALS_SHOWN, ch._ARRIVALS_FRAMED, ch._ARRIVAL_VOICE_HOLDS, ch._TOAST_BATCH_NAMED, ch._ENTRANCE_FRAMES, ch._SCHEDULE_STEER, ch._CEREMONY_UNVOICED):
        d.clear()


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    monkeypatch.setattr(premiere_shown, "PATH", tmp_path / "shown.json")
    restart()
    yield
    restart()


def owed():
    return ch._ARRIVALS_FRAMED.get(ch._runway_key(U)) or []


def test_entrances_already_shown_do_not_come_round_again():
    ch.note_premiere_turn(U, state(["Alpha One", "Bravo Two"], "Bravo Two"))
    ch.note_premiere_narration(U, "Alpha One comes in, and then Bravo Two.")
    restart()
    ch.note_premiere_turn(U, state(["Alpha One", "Bravo Two"], "Bravo Two"))
    assert owed() == []
    assert "ENTRANCES OWED" not in ch._SCHEDULE_STEER.get(ch._runway_key(U), "")
    assert ch._ENTRANCE_FRAMES[ch._runway_key(U)][2], "the arrival on the board was already voiced"


def test_an_entrance_nobody_was_shown_is_still_owed_after_a_restart():
    ch.note_premiere_turn(U, state(["Alpha One"], "Alpha One"))
    ch.note_premiere_narration(U, "Alpha One comes in.")
    restart()
    ch.note_premiere_turn(U, state(["Alpha One", "Bravo Two", "Charlie Three"], "Charlie Three"))
    assert owed() == ["Bravo Two", "Charlie Three"]


def test_the_record_goes_when_the_premiere_is_over_or_the_season_is_reset():
    for end in (lambda: ch.note_premiere_turn(U, state([], None, phase="hoh-competition")), lambda: ch.clear_social_runway(U)):
        ch.note_premiere_turn(U, state(["Alpha One"], "Alpha One"))
        ch.note_premiere_narration(U, "Alpha One comes in.")
        assert premiere_shown.load(ch._runway_key(U))
        end()
        assert premiere_shown.load(ch._runway_key(U)) == {}


def test_a_failed_read_keeps_the_record():
    ch.note_premiere_turn(U, state(["Alpha One"], "Alpha One"))
    ch.note_premiere_narration(U, "Alpha One comes in.")
    ch.note_premiere_turn(U, None)
    assert premiere_shown.load(ch._runway_key(U))
