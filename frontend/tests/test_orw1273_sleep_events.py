"""ORW-1273 (TC-0.14): waking and falling asleep in the player's room are counted with the other engine events."""
from routes import chat_helpers as ch
from src import orwell_accuracy_report as R
from src import world_first_turn as wft
from src.one_check_rules.must_voice import sleep_change_unvoiced


def test_a_named_cue_voices_it():
    assert not sleep_change_unvoiced("Alpha rolls over and yawns.", "Alpha Role", True)
    assert not sleep_change_unvoiced("Alpha goes quiet. Within a minute she is snoring.", "Alpha Role", False)
    assert sleep_change_unvoiced("Alpha asks about the vote.", "Alpha Role", False)
    assert sleep_change_unvoiced("Someone snores.", "Alpha Role", False)


def test_the_post_turn_check_counts_handed_and_unvoiced(monkeypatch):
    got = {}
    monkeypatch.setattr(ch, "_note_counter", lambda u, n, v=1: got.__setitem__(n, got.get(n, 0) + v))
    wft.stash_block("sleep-session", "sleep-owner", {"worldBlock": "THIS TURN", "worldBlockItems": {"mustVoice": [], "wakes": ["Alpha Role"], "fellAsleep": ["Bravo Role"]}})
    ch.check_exits_voiced("sleep-owner", "Alpha sits up and stretches.")
    assert got == {"sleep-events-handed": 2, "sleep-events-unvoiced": 1}


def test_the_report_adds_them_to_the_voiced_share():
    r = R.report_from_rows([{"ts": 1, "session": "s", "counters": {"sleep-events-handed": 2, "sleep-events-unvoiced": 1}}])
    assert (r["voicedEventsHanded"], r["voicedRate"], r["sleepEventsHanded"], r["sleepEventsUnvoiced"]) == (2, 0.5, 2, 1)
