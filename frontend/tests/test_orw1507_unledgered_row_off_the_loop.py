"""ORW-1507: the unledgered-turn ledger row is written off the event loop, like the turn row (ORW-1497).

A live game turn that writes no ledger row gets one in `stream_agent_loop`'s finally (`record_unledgered_turn`, ORW-1014). That write is
`atomic_write_json` with an fsync, and it ran on the loop: the fe-unit 8-worker run of #3880 caught it holding the loop 937 ms (frames
`stream_agent_loop <- record_unledgered_turn <- atomic_write_json`). Here the write is made slow on purpose (0.6 s), so a hold shows up on any
disk; the turn must not hold the loop past the guard, and the row must still be written before the turn ends.
Real agent loop, stubbed model and engine, no network.
"""
import time

import pytest

from tests.test_orw1493_predisplay_off_the_loop import G, GUARD_S, _guarded_turn

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off")]

SLOW_WRITE_S = 0.6


def test_a_turn_with_no_ledger_row_writes_its_unledgered_row_without_holding_the_loop(monkeypatch, tmp_path):
    from src import orwell_sync_ledger as led
    monkeypatch.setattr(led, "LEDGER_PATH", tmp_path / "sync_ledger.json")
    real_write = led.atomic_write_json
    writes = []

    def slow_write(path, data, **kw):
        time.sleep(SLOW_WRITE_S)              # a slow disk's fsync, on whichever thread runs it
        writes.append(path)
        return real_write(path, data, **kw)
    monkeypatch.setattr(led, "atomic_write_json", slow_write)
    before = led.unledgered_count("orw408")
    emitted, guard = _guarded_turn(monkeypatch, "Marla pours the coffee and looks out at the yard. ")
    assert emitted.strip()
    assert led.unledgered_count("orw408") == before + 1, "the turn's unledgered row was not written"
    assert writes, "the ledger was never written"
    assert G.held_s(guard) < GUARD_S, f"the event loop was held {G.held_s(guard) * 1000:.0f} ms (host delay {guard.max_watch_oversleep_s * 1000:.0f} ms): {guard.records}"
    assert not any("record_unledgered_turn" in f for r in guard.records for f in r.get("frames", []))
