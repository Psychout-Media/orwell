"""Turn contract, Settings: every deciding or judging model call runs at temperature 0; the narrator stays at its own setting.
Each test stubs the provider at the one chokepoint (`llm_core.llm_call_async`) and asserts the temperature on the wire. Roles only."""
import asyncio

import pytest

from src import agent_loop as al
from src import orwell_engine as oe
from src import llm_core


class _Stop(Exception):
    pass


HOUSE = [{"id": "npc:1", "name": "Ana Reed"}, {"id": "npc:2", "name": "Ben Cole"}, {"id": "npc:3", "name": "Cy Dunn"}]
NARR = "Ana nods and leans in. \"I promise I will keep you safe this week, and I am in your alliance.\" They shake on the deal and trade a secret."
USER = "I promise I will keep you, Ana. Let us be an alliance. Deal? I will trade you the secret about Ben."


@pytest.fixture
def seen(monkeypatch):
    got = []

    async def fake(*a, **kw):
        got.append(kw)
        raise _Stop()

    monkeypatch.setattr(llm_core, "llm_call_async", fake)

    async def fake_state(user=None, **k):
        return {"started": True, "phase": "social", "house": HOUSE,
                "openDealOffer": {"from": {"id": "npc:1", "name": "Ana Reed"}, "terms": "a deal"},
                "alliancePitches": [{"id": "al:1", "name": "Crew", "members": [{"name": "Ana Reed"}]}]}

    async def fake_ledger(user=None, **k):
        return []

    async def fake_wa(user=None, **k):
        return {"room": "room:a", "present": [{"id": "npc:1", "name": "Ana Reed"}], "nearby": []}

    async def fake_visible(user=None, **k):
        return {"knowledge": [{"id": "fact:1", "content": "Ben hides a thing", "subject": "npc:2"}]}

    monkeypatch.setattr(oe, "get_visible_state", fake_visible)
    monkeypatch.setattr(oe, "get_game_state", fake_state)
    monkeypatch.setattr(oe, "open_ledger_here", fake_ledger)
    monkeypatch.setattr(oe, "whereabouts", fake_wa)
    return got


def _run(coro):
    try:
        return asyncio.new_event_loop().run_until_complete(coro)
    except _Stop:
        return None


EP = ("http://x", "m", {})
CASES = {
    "_move_player_extract": lambda: al._move_player_extract(NARR, USER, *EP, "u"),
    "_merged_turn_extract": lambda: al._merged_turn_extract(NARR, USER, HOUSE, *EP, "u"),
    "_move_npc_extract": lambda: al._move_npc_extract(NARR, USER, HOUSE, *EP, "u"),
    "_auto_record_scene": lambda: al._auto_record_scene(NARR, USER, HOUSE, *EP, "u"),
    "_auto_record_promise": lambda: al._auto_record_promise(USER, HOUSE, *EP, "u"),
    "_auto_record_casting": lambda: al._auto_record_casting(USER, NARR, *EP, "u"),
    "_auto_record_deal": lambda: al._auto_record_deal(NARR, USER, HOUSE, *EP, "u"),
    "_auto_answer_deal_offer": lambda: al._auto_answer_deal_offer(USER, NARR, "u", *EP),
    "_auto_alliance": lambda: al._auto_alliance(NARR, USER, HOUSE, *EP, "u"),
    "_auto_talk_alone": lambda: al._auto_talk_alone(NARR, USER, HOUSE, *EP, "u"),
    "_auto_promise": lambda: al._auto_promise(NARR, USER, HOUSE, *EP, "u"),
    "_auto_confide": lambda: al._auto_confide(NARR, USER, HOUSE, *EP, "u"),
    "_auto_expose_secret": lambda: al._auto_expose_secret(NARR, USER, HOUSE, *EP, "u"),
    "_auto_trade_secret": lambda: al._auto_trade_secret(NARR, USER, HOUSE, *EP, "u"),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_turn_extractor_sends_temperature_zero(seen, name):
    _run(CASES[name]())
    assert seen, f"{name} never reached the provider (the stub gate needs widening)"
    assert all(kw.get("temperature") == 0 for kw in seen), [kw.get("temperature") for kw in seen]


def test_plan_commit_sends_temperature_zero():
    from src import plan_commit
    got = []

    async def call(**kw):
        got.append(kw)
        return "{}"

    people = [{"id": "npc:1", "name": "Ana Reed"}]
    view = {"present": people, "awake": ["npc:1"], "known": people, "rooms": ["room:a"], "here": "room:a", "prev": "", "pending": None}
    try:
        asyncio.new_event_loop().run_until_complete(plan_commit.decide("Ana, come with me to the kitchen.", view, call=call, fence=""))
    except Exception:
        pass
    assert got and got[0].get("temperature") == 0


LONG = NARR + " The kitchen has a green kettle on a shelf by the window and a long wooden table with five chairs. " * 3


def test_room_canon_sends_temperature_zero(seen, monkeypatch):
    from src import orwell_room_canon as rc, orwell_show_brief
    monkeypatch.setattr(orwell_show_brief, "show_brief_enabled", lambda *a, **k: True)
    _run(rc.after_turn(LONG, "u", *EP))
    assert seen and all(kw.get("temperature") == 0 for kw in seen)


def test_open_ledger_sends_temperature_zero(seen, monkeypatch):
    from src import orwell_open_ledger as ol
    _run(ol.after_turn(LONG, "u", *EP, player_message=USER))
    assert seen and all(kw.get("temperature") == 0 for kw in seen)


def test_narration_temperature_is_its_own_setting():
    from src import settings
    assert settings.narration_temperature() == 0.7
