"""ORW-1294 (TC-3.6): when the engine already disposed this message's promise from the reading, the narrator's own `recordInteraction` call writes no second PLAYER promise through its `assurance` field.

A houseguest's assurance, the scene itself, and every turn with the reading off are untouched."""
import asyncio
import json

import pytest

from src import agent_loop as al
from src import orwell_engine
from src import reading_call as rc
from src import reading_dispose as rd
from src import tool_implementations as ti

NPC = "npc:1"


@pytest.fixture
def sent(monkeypatch):
    calls = []

    async def record(content, with_ids=None, user=None, **kw):
        calls.append({"content": content, **kw})
        return {"eventId": "e1"}

    async def refresh(owner, res):
        return None

    monkeypatch.setattr(orwell_engine, "record_interaction", record)
    monkeypatch.setattr(ti, "_refresh_after_model_progression", refresh)
    monkeypatch.setattr(rc, "enabled", lambda: True)
    monkeypatch.setattr(rd, "_PROMISE_TOOK", {"u": rd._msg_key("I won't put you up")})
    return calls


def _call(**extra):
    args = {"content": "A private word in the kitchen.", "withIds": [NPC], "kind": "bonding", **extra}
    out = asyncio.run(ti.do_record_interaction(json.dumps(args), owner="u"))
    assert out["exit_code"] == 0


@pytest.mark.parametrize("raw", [{"kind": "safe"}, {"kind": "vote", "by": "player"}, {"kind": "loyal", "from": "player"}])
def test_the_players_own_assurance_is_not_written_twice_and_the_scene_still_records(sent, raw):
    _call(assurance=raw)
    assert len(sent) == 1 and sent[0]["content"] == "A private word in the kitchen."
    assert "assurance" not in sent[0]


def test_a_houseguests_assurance_is_still_sent(sent, monkeypatch):
    monkeypatch.setattr("src.shown_promise_gate._check_on", lambda: False)  # ORW-1313: with the one check on it is held for the verdict instead
    _call(assurance={"kind": "vote", "by": NPC})
    assert sent[0]["assurance"] == {"kind": "vote", "from": NPC}


def test_a_scene_a_houseguest_led_keeps_its_unnamed_assurance_which_is_theirs(sent):
    _call(actor=NPC, assurance={"kind": "safe"})  # the engine reads an unnamed assurance as the actor's
    assert sent[0]["assurance"] == {"kind": "safe"}


def test_with_no_disposed_promise_or_the_reading_off_the_call_is_as_before(sent, monkeypatch):
    rd._PROMISE_TOOK.clear()
    _call(assurance={"kind": "safe"})
    assert sent[-1]["assurance"] == {"kind": "safe"}
    rd._PROMISE_TOOK["u"] = "left over"
    monkeypatch.setattr(rc, "enabled", lambda: False)
    _call(assurance={"kind": "safe"})
    assert sent[-1]["assurance"] == {"kind": "safe"}
    assert al._reading_promised("u") is False
