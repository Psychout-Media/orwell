"""ORW-1561: the plan call starts while the message is read, and is used only when the planner's prompt is the same after the player's own act. Roles only."""
import asyncio

import pytest

from src import plan_commit as pc

ROLES = [("npc:1", "Alpha Role"), ("npc:2", "Bravo Role")]


class _Engine:
    def __init__(self):
        self.room, self.here = "kitchen", ["npc:1"]

    async def get_game_state(self, user=None):
        return {"started": True, "house": [{"id": i, "name": n, "status": "active"} for i, n in ROLES], "asleep": []}

    async def game_status(self, user=None):
        return {"pending": None}

    async def whereabouts(self, user=None):
        return {"room": self.room, "present": [{"id": i} for i in self.here]}


class _Model:
    def __init__(self, fail_first=False):
        self.prompts, self.fail_first = [], fail_first

    async def __call__(self, **kw):
        self.prompts.append(kw["messages"][-1]["content"])
        await asyncio.sleep(0.05)
        if self.fail_first and len(self.prompts) == 1:
            raise RuntimeError("provider")
        return "{}"


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setattr(pc, "enabled", lambda: True)
    yield
    pc._EARLY.clear()


def _turn(model, *, act=None):
    """The slot's order: start early, the player's own act is applied while the message is read, then the planner slot runs."""
    async def go():
        engine = _Engine()
        pc.start_early("What do you make of this week?", "orw1561", engine=engine, call=model)
        await asyncio.sleep(0.02)
        if act:
            act(engine)
        await pc.commit_before_narrator("What do you make of this week?", "orw1561", engine=engine, call=model)

    asyncio.new_event_loop().run_until_complete(go())


def test_a_turn_that_moves_nothing_asks_the_planner_once():
    model = _Model()
    _turn(model)
    assert len(model.prompts) == 1


def test_a_turn_that_changes_the_room_plans_again_from_the_new_room():
    model = _Model()
    _turn(model, act=lambda e: (setattr(e, "room", "backyard"), setattr(e, "here", ["npc:2"])))
    assert len(model.prompts) == 2
    assert "backyard" in model.prompts[-1].split("The player is in:")[1].splitlines()[0]
    assert "Bravo Role" in model.prompts[-1].split("ELSEWHERE")[0]


def test_a_failed_early_call_is_asked_again():
    model = _Model(fail_first=True)
    _turn(model)
    assert len(model.prompts) == 2
