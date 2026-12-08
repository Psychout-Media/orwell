"""ORW-1299: how often an after-the-reply extractor still has to commit on a turn the reading call read."""
import pytest

from src import orwell_sync_ledger as led




def _row(user, *, counters=(), belts=()):
    for name in counters:
        led.note_counter(user, name)
    for name in belts:
        led.note_belt_fire(user, name)
    led.record_turn(user, session="s", turn_id="t", beat_seq_before=1, beat_seq_after=1, tools_called=[])
    return led.get_recent(user, 1)[-1]["counters"]


def test_an_extractor_that_commits_after_a_read_turn_is_a_miss():
    got = _row("orw1299-a", counters=["reading-calls"], belts=["auto-confide", "claim-commit:moveTo", "auto-record-scene", "auto-record-promise"])
    assert got["reading-missed:auto-record-promise"] == 1
    assert got["reading-turns-read"] == 1
    assert got["reading-missed:auto-confide"] == 1 and got["reading-missed:claim-commit:moveTo"] == 1
    assert "reading-missed:auto-record-scene" not in got  # open texture, not a closed fact


def test_a_read_turn_with_no_extractor_still_counts_as_a_turn():
    got = _row("orw1299-b", counters=["reading-calls"])
    assert got["reading-turns-read"] == 1 and not [k for k in got if k.startswith("reading-missed:")]


@pytest.mark.parametrize("counters", [[], ["reading-calls", "reading-fallback"]])
def test_a_turn_the_reading_did_not_read_is_not_counted(counters):
    got = _row("orw1299-c%d" % len(counters), counters=counters, belts=["auto-confide"])
    assert "reading-turns-read" not in got and not [k for k in got if k.startswith("reading-missed:")]
