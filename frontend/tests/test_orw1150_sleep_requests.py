"""ORW-1150 (prod 11-28, Ryne): three sleep requests were refused by the bed-intent check, so turnIn was never offered and the narrator jumped to morning in prose while the engine stayed at night.
ORW-1650: whether a message is the player's own sleep act is the turn's ONE reading's read (a `bed` proposal), not a word list. A polite request ("I would like to...") and a bare command ("Sleep.")
are what the reading prompt calls `bed`; the reading is stubbed here to the typed result each label expects (no model), and a `bed` read puts turnIn on the wire while a talk read never does."""
import pytest

PROD_SHAPES = [
    "I would like to go to bed.",
    "Sleep.",
    "I would like to go to sleep now... please... im tired. ...",
]
MORE_YES = ["I'd like to go to bed", "Go to sleep.", "Bed.", "Goodnight", "I want to go to sleep now",
            "let me sleep", "okay, sleep now please", "I'm gonna sleep", "Time for bed."]
STILL_NO = ["I would go to bed if Jace left.", "Do you want to sleep?", "She would like to go to bed.",
            "I don't want to go to sleep yet.", "Is Scott sleeping in this room?", "Maybe I'll go to bed later.",
            "I would like to talk to Jace before bed.", "sleep tight, Valerie", "I want to know where Scott sleeps.",
            "Bedtime story?", "I would like to know whose bed this is."]
NIGHT = {"timeOfDay": "night", "started": True}


def _read(kind):
    from src import reading_turn as rt
    rt.clear()
    rt.start_turn("u1150")
    rt.put("u1150", "m", {"outcome": "read", "proposals": [{"kind": kind, "targets": {"ids": [], "room": None}, "words": "x", "pressed": []}]})


@pytest.fixture(autouse=True)
def _clean():
    from src import reading_turn as rt
    yield
    rt.clear()


@pytest.mark.parametrize("text", PROD_SHAPES + MORE_YES)
def test_a_bed_read_forces_turn_in(text):
    from src.agent_loop import _forced_tool_choice_for_bedtime
    _read("bed")
    assert _forced_tool_choice_for_bedtime(set(), status=NIGHT, tools_sent={"turnIn"}, user="u1150") == {"type": "function", "function": {"name": "turnIn"}}, text


@pytest.mark.parametrize("text", STILL_NO)
def test_a_talk_read_never_forces_turn_in(text):
    from src.agent_loop import _forced_tool_choice_for_bedtime, _player_means_bed_now
    _read("talk")
    assert _player_means_bed_now("u1150") is False
    assert _forced_tool_choice_for_bedtime(set(), status=NIGHT, tools_sent={"turnIn"}, user="u1150") is None, text
