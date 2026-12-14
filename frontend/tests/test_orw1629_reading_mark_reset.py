"""ORW-1629: a turn that died partway (a Stop, a timeout, a disconnect) must not leave the "this turn's message was read" mark set for the player's NEXT turn: that turn would run its
prose request without the reading's tools and its changes would be silently ignored. The mark is cleared at the start of every player turn, before the reading runs. Roles only."""
import importlib
import re
from pathlib import Path

rt = importlib.import_module("src.reading_turn")


def test_a_turn_stopped_after_the_reading_leaves_no_mark_for_the_next_turn():
    rt.start_turn("owner")
    rt._mark("owner", {"outcome": "read"})          # the reading ran for the first turn ...
    assert rt.turn_was_read("owner") is True
    # ... and the turn died here (a Stop: nothing clears the mark on that path). The next player turn opens:
    rt.start_turn("owner")
    assert rt.turn_was_read("owner") is False and rt.turn_reading_failed("owner") is False


def test_a_failed_reading_mark_is_cleared_the_same_way():
    rt._mark("owner", {"outcome": "fallback-timeout"})
    assert rt.turn_reading_failed("owner") is True
    rt.start_turn("owner")
    assert rt.turn_reading_failed("owner") is False


def test_every_player_turn_starts_by_clearing_it_before_the_reading_runs():
    src = (Path(__file__).resolve().parent.parent / "routes" / "chat_helpers.py").read_text()
    start = src.index("_reading_start_turn(user)")
    first_reading = min(i for i in (src.find("reading_decides_acts(user)", start - 4000), src.find("dispose_before_narrator(", start - 4000)) if i != -1)
    assert start < first_reading, "start_turn must come before the reading's first use in the turn"
    assert len(re.findall(r"_reading_start_turn\(user\)", src)) == 1
