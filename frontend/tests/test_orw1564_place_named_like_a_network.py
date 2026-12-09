"""ORW-1564: a place whose name starts like a TV network is not the network. Dev rehearsal 2026-12-08: a hometown line in a toast was removed for "on the Fox River"."""
import pytest

from src import agent_loop as al


def scrubbed(line: str) -> str:
    return al._scrub_game_leak(line, game=True)


@pytest.mark.parametrize("line", ["We grew up on the Fox River.", "On the Fox River, and I could tell you the water level.", "I keep a boat on the Fox Cities side.", "The shop is on Bravo Lane."])
def test_a_place_name_is_kept(line):
    assert scrubbed(line) == line


@pytest.mark.parametrize("line", ["This show airs on Fox.", "You saw it on Fox News.", "They watched it on ABC, every night.", "Bravo network would love this."])
def test_the_broadcaster_is_still_removed(line):
    assert scrubbed(line) != line
