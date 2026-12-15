"""ORW-1475: after an in-place update takes over, the new build's first real turn is watched; if it fails the previous build comes back.

  * the watch ends "passed" on a good first turn, "failed" on a failed one or a front end that stops answering, "no-turn" when nobody plays in the window;
  * a switch with the watch on reports it, and the command exits 4 only for "failed" (the updater then rolls back through the same hand-over in reverse);
  * a chat turn's generator fault counts as a failed turn, a clean turn as ok, a provider-style error frame inside a finished stream is not a build fault;
  * the updater treats exit 4 as switched, lets go of its lock and becomes --rollback with no watch of its own.
Roles only."""
import asyncio
import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DEPLOY = REPO / "deploy"


@pytest.fixture()
def drv():
    sys.path.insert(0, str(DEPLOY))
    spec = importlib.util.spec_from_file_location("orwell_switch_watch_under_test", DEPLOY / "orwell_switch.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    yield mod
    sys.path.remove(str(DEPLOY))


def _watch(drv, monkeypatch, replies, seconds=5.0):
    it = iter(replies)
    clock = {"t": 0.0}

    def http(method, url, **kw):
        r = next(it, {})
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(drv, "http_json", http)

    def sleep(s):
        clock["t"] += max(s, 1.0)
    return drv.watch_first_turn("http://x", "h", seconds, 0.0, sleep=sleep, now=lambda: clock["t"])


def test_a_good_first_turn_passes(drv, monkeypatch):
    assert _watch(drv, monkeypatch, [{}, {"modelTurns": {"firstOutcome": "ok"}}]) == "passed"


def test_a_failed_first_turn_fails_even_if_a_later_one_would_pass(drv, monkeypatch):
    assert _watch(drv, monkeypatch, [{"modelTurns": {"firstOutcome": "failed", "ok": 1}}]) == "failed"


def test_nobody_playing_in_the_window_is_not_a_failure(drv, monkeypatch):
    assert _watch(drv, monkeypatch, [{}] * 20) == "no-turn"


def test_a_front_end_that_stops_answering_fails_the_watch(drv, monkeypatch):
    assert _watch(drv, monkeypatch, [RuntimeError("down")] * 10, seconds=20) == "failed"


def test_a_few_missed_answers_are_forgiven(drv, monkeypatch):
    assert _watch(drv, monkeypatch, [RuntimeError("blip"), RuntimeError("blip"), {"modelTurns": {"firstOutcome": "ok"}}], seconds=20) == "passed"


def test_the_switch_reports_the_watch_and_exits_4_only_on_failure(drv, monkeypatch, tmp_path):
    from tests.test_orw1475_slot_switch import Units  # the same fakes as the switch tests
    u = Units(drv, monkeypatch, tmp_path, new_state={"activated": True, "tookPublic": True, "modelTurns": {"firstOutcome": "failed"}})
    u.args.watch_seconds = 3.0
    monkeypatch.setattr(drv.time, "sleep", lambda s: None)
    report = drv.perform_switch(u.args, sleep=lambda s: None)
    assert report["ok"] and report["watch"] == "failed"
    monkeypatch.setattr(drv, "perform_switch", lambda a: report)
    assert drv.main(["switch"]) == 4
    monkeypatch.setattr(drv, "perform_switch", lambda a: {**report, "watch": "passed"})
    assert drv.main(["switch"]) == 0


def test_the_watch_is_off_unless_asked_for(drv):
    assert drv.parser().parse_args(["switch"]).watch_seconds == 0


def test_a_generator_fault_is_a_failed_turn_and_a_clean_turn_is_ok(monkeypatch):
    from src import orwell_stream_failure as sf, turn_outcomes
    turn_outcomes.reset()
    monkeypatch.setattr(sf, "handle", lambda *a, **k: False)

    async def good():
        yield "data: hello\n\n"
        yield "data: [DONE]\n\n"

    async def bad():
        yield "data: hello\n\n"
        raise ValueError("boom")

    async def run(factory):
        return [c async for c in sf.guard_stream(factory, session="s", user="u")]
    asyncio.run(run(good))
    assert turn_outcomes.snapshot() == {"ok": 1, "failed": 0, "firstOutcome": "ok"}
    turn_outcomes.reset()
    asyncio.run(run(bad))
    assert turn_outcomes.snapshot() == {"ok": 0, "failed": 1, "firstOutcome": "failed"}


def test_the_first_outcome_stays_fixed():
    from src import turn_outcomes
    turn_outcomes.reset()
    turn_outcomes.note(False)
    turn_outcomes.note(True)
    assert turn_outcomes.snapshot()["firstOutcome"] == "failed"
    turn_outcomes.reset()


def test_the_updater_rolls_back_through_its_own_rollback_on_exit_4():
    update = (DEPLOY / "orwell-update.sh").read_text()
    lib = (DEPLOY / "orwell-inplace.sh").read_text()
    assert "4) __SWITCHED=1; __WATCH_FAILED=1" in update
    assert "watch_failed_roll_back" in update and 'exec bash "${BASH_SOURCE[0]}" --rollback' in update and 'flock -u "$ORWELL_UPDATE_LOCK_FD"' in update
    assert "export ORWELL_UPDATE_WATCH_SECONDS=0" in update, "a rollback is not watched"
    assert "return 4" in lib and "--watch-seconds" in lib
