"""ORW-1295 (TC-3.7): one scene record per message. When the reading already recorded the player's act, the plan's scene writes no second record; a pledge still rides. Roles only."""
import asyncio
import importlib

import pytest

importlib.import_module("src.agent_tools")
rd = importlib.import_module("src.reading_dispose")
pc = importlib.import_module("src.plan_commit")
af = importlib.import_module("src.act_first")
from test_orw1290_reading_dispose import P, read  # noqa: E402
from test_orw1296_other_recorded import RecEng, other  # noqa: E402


class Eng(RecEng):
    async def get_game_state(self, user=None):
        return {"started": True, "house": [{"id": "hg1", "name": "Alfa"}, {"id": "hg2", "name": "Bravo"}]}

    async def game_status(self, user=None):
        return {}

    async def whereabouts(self, user=None):
        return {"room": "kitchen", "present": [{"id": "hg2"}]}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.setenv("ORWELL_READING_CALL", "1")
    monkeypatch.setenv("ORWELL_COMMIT_FROM_PLAN", "1")
    af.take_stash("u")
    pc.take_stash("u")
    rd.other_recorded("u")
    rd._RECORDED_MESSAGE.clear()


def plan(monkeypatch, msg_id, pledge=None):
    sc = {"withIds": ["hg2"], "kind": "bonding", "content": "a scene", **({"pledge": pledge} if pledge else {})}

    async def decide(text, view, **kw):
        return {"scene": dict(sc), "moves": [], "codes": [], "outcome": "planned", "latencyMs": 1.0}
    monkeypatch.setattr(pc, "decide", decide)
    asyncio.run(pc.commit_before_narrator("odd act", "u", engine=Eng(), call=object(), client_msg_id=msg_id))
    st = pc.take_stash("u")
    return st["scene"] if st else None


def reading_records(msg_id):
    assert asyncio.run(rd.dispose_before_narrator("odd act", "u", msg_id, engine=Eng(), reading=read(other()))) is True


def test_the_plan_writes_no_second_record_for_a_message_the_reading_recorded(monkeypatch):
    reading_records("m1")
    assert plan(monkeypatch, "m1") is None


def test_the_next_message_records_as_before(monkeypatch):
    reading_records("m1")
    assert plan(monkeypatch, "m2") is not None
    assert plan(monkeypatch, None) is not None


def test_a_pledge_still_rides_on_the_plan(monkeypatch):
    reading_records("m1")
    assert plan(monkeypatch, "m1", pledge={"assurance": {"kind": "loyal"}}) is not None
