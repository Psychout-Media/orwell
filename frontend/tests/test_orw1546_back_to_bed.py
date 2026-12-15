"""ORW-1546: after an early wake, going back to bed until morning reaches the engine instead of being talked away."""
import pytest

from src import agent_loop as A

ASK = "I head to bed and sleep until morning."
EARLY = {"started": True, "timeOfDay": "morning", "earlyMorning": True}


@pytest.fixture(autouse=True)
def _reading():
    """ORW-1650: the reading's `bed` read for this message (the words are no gate any more)."""
    from src import reading_turn as rt
    rt.clear()
    rt.start_turn(None)
    rt.put(None, "m", {"outcome": "read", "proposals": [{"kind": "bed", "targets": {"ids": [], "room": None}, "words": ASK, "pressed": []}]})
    yield
    rt.clear()


def _choice(status):
    return A._forced_tool_choice_for_bedtime(set(), status=status, tools_sent={"turnIn"})


def test_up_before_the_house_the_bed_is_taken():
    assert _choice(EARLY)["function"]["name"] == "turnIn"
    assert A._bedtime_held_note(set(), status=EARLY) is None


@pytest.mark.parametrize("tod", ["morning", "afternoon", "evening"])
def test_after_the_wake_up_call_the_day_still_holds_the_bed(tod):
    status = {"started": True, "timeOfDay": tod}
    assert _choice(status) is None
    assert A._bedtime_held_note(set(), status=status)


def test_something_open_before_the_call_is_said_never_slept_through():
    status = {**EARLY, "pending": {"kind": "nominations"}}
    assert _choice(status) is None
    assert "still open" in A._bedtime_blocked_note(status)
