"""ORW-1248 (turn contract step 3, slice 3: promises). The player's own promise is read by the reading call and disposed by the engine (`reading_dispose.dispose_promises`); the after-reply back-fill
that read the player's words again for a promise (ORW-860) is gone. A houseguest's voiced promise (`_auto_promise`) is a different belt and stays."""
import inspect

from src import agent_gates, agent_loop


def test_the_player_promise_backfill_is_gone():
    assert not hasattr(agent_loop, "_auto_record_promise")
    assert not hasattr(agent_gates, "want_promise_backfill")
    src = inspect.getsource(agent_loop)
    assert '"auto-record-promise"' not in src and "_turn_promise_backfills" not in src


def test_the_houseguests_voiced_promise_belt_stays():
    assert hasattr(agent_loop, "_auto_promise")
