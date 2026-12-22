"""ORW-1461: the premiere-shown record, the belt-state snapshot and the season-outcome row no longer hold the event loop when
written from async code. Each runs through its real caller path with `atomic_write_json` slowed to 1.0 s while a ticking task
measures how long the loop went unanswered. Roles only."""
import asyncio
import json
import time

import pytest

from core import atomic_io
from src import belt_state_persist as BP
from src import orwell_outcomes as OUT
from src import premiere_shown as PS
from tests.test_orw1461_saves_off_loop import LAG_LIMIT_S, REAL_WRITE, SLOW_S, _max_lag, _slow  # noqa: F401


@pytest.fixture
def premiere_world(tmp_path, monkeypatch):
    from routes import chat_helpers as CH
    monkeypatch.setattr(PS, "PATH", tmp_path / "premiere.json")
    for store in (CH._ARRIVALS_NAMED, CH._ARRIVALS_FRAMED, CH._ARRIVALS_SHOWN, CH._TOAST_BATCH_NAMED, CH._PREMIERE_TOAST_SPEAKERS):
        store.clear()
    CH._ARRIVALS_FRAMED[CH._runway_key("u")] = ["Nominee Seat", "Veto Seat"]
    yield CH
    for store in (CH._ARRIVALS_NAMED, CH._ARRIVALS_FRAMED, CH._ARRIVALS_SHOWN, CH._TOAST_BATCH_NAMED, CH._PREMIERE_TOAST_SPEAKERS):
        store.clear()


def test_premiere_narration_note_does_not_hold_the_loop(premiere_world, monkeypatch):
    calls = []
    monkeypatch.setattr(PS, "atomic_write_json", _slow(calls))

    async def body():  # the real caller: the post-turn desync check
        await premiere_world.record_post_turn_desync_check("u", "Nominee Seat walks in, and Veto Seat follows.")

    lag = asyncio.run(_max_lag(body))
    assert len(calls) == 1, "the save never reached atomic_write_json"
    assert lag < LAG_LIMIT_S, f"the loop went unanswered for {lag * 1000:.0f} ms"


def test_premiere_bytes_match_the_sync_save(premiere_world, tmp_path, monkeypatch):
    asyncio.run(premiere_world.note_premiere_narration_async("u", "Nominee Seat walks in."))
    got = PS.PATH.read_bytes()
    PS.PATH = tmp_path / "premiere2.json"
    premiere_world._ARRIVALS_NAMED.clear()
    premiere_world.note_premiere_narration("u", "Nominee Seat walks in.")
    assert got == PS.PATH.read_bytes()
    assert json.loads(got)


def test_premiere_back_to_back_saves_end_with_the_second(tmp_path, monkeypatch):
    monkeypatch.setattr(PS, "PATH", tmp_path / "p.json")
    first = []

    def write(path, data, *, indent=None):
        if not first:
            first.append(1)
            time.sleep(SLOW_S)  # the first write is the slow one: a second thread would overtake it
        REAL_WRITE(path, data, indent=indent)
    monkeypatch.setattr(PS, "atomic_write_json", write)

    async def go():
        a = asyncio.create_task(PS.save_async("u", {"a"}, None, None))
        b = asyncio.create_task(PS.save_async("u", {"a", "b"}, None, None))
        await asyncio.gather(a, b)
    asyncio.run(go())
    assert PS.load("u")["named"] == ["a", "b"]


@pytest.fixture
def quiet_belt_saver():
    """The belt-state saver is process-global: any earlier test that ran an agent turn left a `save_soon` debounce Timer (a daemon thread that
    calls `save_now` ~1 s later), and that thread lands in whichever test is running then, calling the stubbed write/snapshot of the test under
    way (`calls == 2`, `n == 3`). Cancel the pending timer and join any that already fired before the test installs its stubs, and drop retry
    tasks an earlier closed loop left behind."""
    import threading
    for _ in range(100):
        with BP._LOCK:
            t = BP._TIMER
            if t is not None:
                t.cancel()
                BP._TIMER = None
        stray = [th for th in threading.enumerate() if isinstance(th, threading.Timer) and getattr(th, "function", None) is BP._timer_fire]
        for th in stray:
            th.join(timeout=10)
        if not stray:
            break
    BP._RETRY_TASKS.clear()
    yield


@pytest.mark.usefixtures("quiet_belt_saver")
def test_belt_state_reset_save_does_not_hold_the_loop(tmp_path, monkeypatch):
    from routes import chat_helpers as CH
    monkeypatch.setattr(BP, "BELT_STATE_PATH", tmp_path / "belt.json")
    calls = []
    monkeypatch.setattr(BP, "atomic_write_json", _slow(calls))

    async def body():  # the real caller: the season-reset listener
        CH._forget_season_pacing("u")
        await asyncio.sleep(0)
        while BP._RETRY_TASKS:  # the write is on its worker thread; let it finish without blocking the loop
            await asyncio.sleep(0.01)

    lag = asyncio.run(_max_lag(body))
    assert len(calls) == 1
    assert lag < LAG_LIMIT_S, f"the loop went unanswered for {lag * 1000:.0f} ms"
    assert json.loads((tmp_path / "belt.json").read_text())["v"] == 1


@pytest.mark.usefixtures("quiet_belt_saver")
def test_belt_state_off_loop_bytes_and_order(tmp_path, monkeypatch):
    monkeypatch.setattr(BP, "BELT_STATE_PATH", tmp_path / "belt.json")
    monkeypatch.setattr(BP, "snapshot", lambda: {"v": 1, "n": len(BP._RETRY_TASKS), "t": 1})
    BP.save_now()
    want = (tmp_path / "belt.json").read_bytes()
    (tmp_path / "belt.json").unlink()
    assert BP._SEQ >= BP._WRITTEN_SEQ

    seen = []
    monkeypatch.setattr(BP, "snapshot", lambda: seen.append(1) or {"v": 1, "n": len(seen)})

    async def go():
        BP.save_now_off_loop()
        BP.save_now_off_loop()  # a second save asked right behind the first
        while BP._RETRY_TASKS:
            await asyncio.sleep(0.01)
    asyncio.run(go())
    assert json.loads((tmp_path / "belt.json").read_text())["n"] == 2  # an older snapshot never lands over the newer
    assert want == json.dumps({"v": 1, "n": 0, "t": 1}, indent=2).encode("utf-8")


def test_belt_state_off_loop_without_a_loop_is_the_plain_save(tmp_path, monkeypatch):
    monkeypatch.setattr(BP, "BELT_STATE_PATH", tmp_path / "belt.json")
    BP.save_now_off_loop()
    assert (tmp_path / "belt.json").exists()


def test_season_outcome_row_does_not_hold_the_loop(tmp_path, monkeypatch):
    from routes import orwell_routes as R
    from src import orwell_engine, orwell_seasons
    monkeypatch.setattr(OUT, "OUTCOMES_PATH", tmp_path / "outcomes.json")
    calls = []
    monkeypatch.setattr(OUT, "atomic_write_json", _slow(calls))

    async def state(user=None):
        return {"started": True, "finished": True, "player": {"name": "Player Seat"}}

    async def recap(user=None):
        return {"winner": {"name": "Winner Seat"}, "highlights": [], "weeksPlayed": 9}

    async def social(user):
        return 3
    monkeypatch.setattr(orwell_engine, "get_game_state", state)
    monkeypatch.setattr(orwell_engine, "season_recap", recap)
    monkeypatch.setattr(R, "_count_player_social_scenes", social)

    async def body():
        assert await R._capture_season_outcome("u") is True

    lag = asyncio.run(_max_lag(body))
    assert len(calls) == 1
    assert lag < LAG_LIMIT_S, f"the loop went unanswered for {lag * 1000:.0f} ms"
    assert json.loads(OUT.OUTCOMES_PATH.read_text())


def test_season_outcome_is_still_idempotent_after_the_move(tmp_path, monkeypatch):
    monkeypatch.setattr(OUT, "OUTCOMES_PATH", tmp_path / "outcomes.json")

    async def go():
        a = await asyncio.to_thread(OUT.record_outcome, "u", season=1, placement="winner", social_scenes=1, competition_wins=0, jury_margin=None, winner_name="W")
        b = await asyncio.to_thread(OUT.record_outcome, "u", season=1, placement="winner", social_scenes=1, competition_wins=0, jury_margin=None, winner_name="W")
        return a, b
    assert asyncio.run(go()) == (True, False)
