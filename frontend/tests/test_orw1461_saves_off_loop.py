"""ORW-1461: the card-repair report save and the season checklist save never hold the event loop.

Measured over 29 kit casts: `atomic_write_json` called from `orwell_card_repair._save` held the loop 15 times (worst 2.4 s) and
from `orwell_season_checklist._save` 5 times (worst 1.1 s). Here each save runs through its real caller path with a slowed
`atomic_write_json` (400 ms) and a large payload; a ticking task measures how long the loop went unanswered. Roles only.
"""
import asyncio
import json
import time

import pytest

from core import atomic_io
from src import orwell_card_repair as R
from src import orwell_season_checklist as SC

SLOW_S = 1.0  # a wide margin: only a write that really blocks the loop can show a gap near this, not a busy runner
LAG_LIMIT_S = 0.5
REAL_WRITE = atomic_io.atomic_write_json


def _slow(calls=None):
    def write(path, data, *, indent=None):
        if calls is not None:
            calls.append(path)
        time.sleep(SLOW_S)
        REAL_WRITE(path, data, indent=indent)
    return write


async def _max_lag(body):
    """Run `body` while a task ticks every 10 ms; return the longest gap between ticks."""
    worst, stop = [0.0], asyncio.Event()

    async def tick():
        last = time.perf_counter()
        while not stop.is_set():
            await asyncio.sleep(0.01)
            now = time.perf_counter()
            worst[0] = max(worst[0], now - last)
            last = now
    t = asyncio.create_task(tick())
    await asyncio.sleep(0.05)
    try:
        await body()
    finally:
        stop.set()
        await t
    return worst[0]


def _big_report():
    return {"season": "s", "version": R.CHECK_VERSION, "guests": {f"npc:{i}": {"done": True} for i in range(300)},
            "entries": [{"id": f"npc:{i}", "field": "biography", "rule": "story-age", "outcome": "repaired"} for i in range(300)]}


@pytest.fixture
def repair_world(tmp_path, monkeypatch):
    from src import orwell_cast_authoring as A
    monkeypatch.setattr(R, "REPORT_DIR", tmp_path)
    monkeypatch.setattr(R, "_busy", lambda user: False)
    monkeypatch.setattr(R, "_transcript", lambda user: [])
    cast = [{"id": "npc:1", "name": "Nominee Seat", "age": 31, "biography": "Nominee coaches. They are 31.",
             "physicalCharacteristics": {}}]

    async def full(user):
        return {"started": True, "house": cast}
    monkeypatch.setattr(A, "full_cast_for", full)
    return tmp_path


@pytest.fixture
def checklist_world(tmp_path, monkeypatch):
    monkeypatch.setattr(SC, "CHECKLIST_PATH", tmp_path / "season_checklist.json")
    SC._ACTIVE.clear()
    return tmp_path


def test_card_repair_save_does_not_hold_the_loop(repair_world, monkeypatch):
    calls = []
    monkeypatch.setattr(R, "atomic_write_json", _slow(calls))

    async def body():
        await R.note_fit_audited("u")  # the real caller path: it ends in `_save`
        await R._save_async("u", _big_report())

    lag = asyncio.run(_max_lag(body))
    assert len(calls) == 2, "the saves never reached atomic_write_json"
    assert lag < LAG_LIMIT_S, f"the loop went unanswered for {lag * 1000:.0f} ms"


def test_season_checklist_save_does_not_hold_the_loop(checklist_world, monkeypatch):
    SC.begin_season("u", hold=False)  # written before the slow patch: a season start is not under test
    calls = []
    monkeypatch.setattr(SC, "atomic_write_json", _slow(calls))

    async def step(owner):
        return {"accepted": True}

    async def body():
        await SC.tracked("u", SC.WORLD_SNAPSHOT, step, "u")  # running + done: two saves

    lag = asyncio.run(_max_lag(body))
    assert len(calls) == 2
    assert lag < LAG_LIMIT_S, f"the loop went unanswered for {lag * 1000:.0f} ms"
    assert SC.get_record("u")["steps"][SC.WORLD_SNAPSHOT]["status"] == "done"


def test_card_repair_bytes_are_what_the_sync_save_wrote(repair_world):
    report = _big_report()
    asyncio.run(R._save_async("u", report))
    got = R.report_path("u").read_bytes()
    R._save("u2", report)
    assert got == R.report_path("u2").read_bytes() == json.dumps(report, indent=2).encode("utf-8")
    assert not list(repair_world.glob("*.tmp.*")), "a temp file was left behind"


def test_card_repair_saves_the_report_as_it_was_when_asked(repair_world):
    report = {"guests": {"a": {"done": True}}, "entries": []}

    async def go():
        t = asyncio.create_task(R._save_async("u", report))
        await asyncio.sleep(0)  # the save has started (copied the report, handed it to the writer)
        report["entries"].append("later edit")  # the caller carries on before the write runs
        await t
    asyncio.run(go())
    assert json.loads(R.report_path("u").read_text())["entries"] == []


def test_card_repair_back_to_back_saves_end_with_the_second(repair_world, monkeypatch):
    first_slow = []

    def write(path, data, *, indent=None):
        if not first_slow:
            first_slow.append(1)
            time.sleep(SLOW_S)  # the first write is the slow one: a second thread would overtake it
        REAL_WRITE(path, data, indent=indent)
    monkeypatch.setattr(R, "atomic_write_json", write)

    async def go():
        a = asyncio.create_task(R._save_async("u", {"which": "first"}))
        b = asyncio.create_task(R._save_async("u", {"which": "second"}))
        await asyncio.gather(a, b)
    asyncio.run(go())
    assert json.loads(R.report_path("u").read_text()) == {"which": "second"}


def test_checklist_bytes_are_unchanged_and_the_write_is_done_before_the_next_read(checklist_world):
    SC.begin_season("u", hold=False)
    sid = SC.get_record("u")["sid"]

    async def go():
        assert await SC._update_async("u", lambda r: SC._set(r, SC.WORLD_SNAPSHOT, "running", attempts=1), sid)
        return SC.get_record("u")["steps"][SC.WORLD_SNAPSHOT]["status"]  # read straight back
    assert asyncio.run(go()) == "running"
    owners = SC._load()
    assert SC.CHECKLIST_PATH.read_bytes() == json.dumps({"v": 1, "owners": owners}, indent=1).encode("utf-8")


def test_checklist_back_to_back_updates_end_with_the_second(checklist_world, monkeypatch):
    SC.begin_season("u", hold=False)
    sid = SC.get_record("u")["sid"]
    monkeypatch.setattr(SC, "atomic_write_json", _slow())

    async def go():
        await SC._update_async("u", lambda r: SC._set(r, SC.WORLD_SNAPSHOT, "running"), sid)
        await SC._update_async("u", lambda r: SC._set(r, SC.WORLD_SNAPSHOT, "done"), sid)
    asyncio.run(go())
    assert SC.get_record("u")["steps"][SC.WORLD_SNAPSHOT]["status"] == "done"
