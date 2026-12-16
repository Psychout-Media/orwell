"""ORW-781: a plain lie the player tells a houseguest is recorded as the player's claim, read from the MEANING of the message (the turn reading), not from a word check; a question records nothing.
Roles only; no model call."""
import asyncio

import pytest

from src import reading_call as rc
from src import reading_dispose as rd

ROSTER = {"npc:1": "A", "npc:2": "B", "npc:3": "C"}
STATEMENT = {"to": "npc:1", "about": "npc:2", "kind": "targets-you"}


def _proposal(**extra):
    return {"kind": "talk", "targets": {"ids": ["npc:1"]}, "words": "x", "sure": True, "statement": dict(STATEMENT), **extra}


def _parse(proposals):
    return rc.validate([{"name": rc.TOOL_NAME, "arguments": {"proposals": proposals}}], roster=ROSTER, rooms=[])


def test_the_schema_offers_the_statement_with_meaning_not_a_phrase_list():
    st = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]["statement"]
    assert set(st["properties"]["kind"]["enum"]) == set(rc.STATEMENT_KINDS)
    assert "question" in st["description"].lower() and "leave it out" in st["description"].lower()


def test_a_told_claim_survives_the_parse_with_closed_fields_only():
    out = _parse([_proposal()])
    assert out[0]["statement"] == STATEMENT


@pytest.mark.parametrize("bad", [{"to": "npc:9", "about": "npc:2", "kind": "targets-you"},
                                 {"to": "npc:1", "about": "npc:1", "kind": "targets-you"},
                                 {"to": "npc:1", "about": "npc:2", "kind": "made-up"},
                                 {"to": "npc:1", "about": "npc:2", "kind": "going-after", "object": "npc:2"}])
def test_junk_is_dropped_never_coerced(bad):
    out = _parse([_proposal(statement=bad)])
    assert "statement" not in out[0]


def test_an_unsure_reading_records_no_claim():
    assert "statement" not in _parse([_proposal(sure=False)])[0]


def test_the_claim_rides_the_scene_for_that_message_only_and_a_question_move_carries_none():
    rd.note_statement("u", "Dana is after you. Trust me.", [_proposal()])
    assert rd.statement_read("u", ["npc:1"]) == STATEMENT
    assert rd.statement_read("u", ["npc:3"]) is None  # the listener is not in the scene being recorded
    rd.note_statement("u", "Is Dana after you?", [_proposal()])
    assert rd.statement_read("u", ["npc:1"]) is None  # all-question: nothing is recorded
    rd.note_statement("u", "Hello there.", [{"kind": "talk", "targets": {"ids": ["npc:1"]}}])
    assert rd.statement_read("u", ["npc:1"]) is None  # a new message clears the last one's claim


# ---- through the model's own recordInteraction call and the engine door ----------------------------------------
import json

from src import orwell_engine
from src import tool_implementations as ti


@pytest.fixture
def sent(monkeypatch):
    calls = []

    async def record(content, with_ids=None, user=None, **kw):
        calls.append({"content": content, "with_ids": with_ids, **kw})
        return {"eventId": "e1"}

    async def refresh(owner, res):
        return None

    monkeypatch.setattr(orwell_engine, "record_interaction", record)
    monkeypatch.setattr(ti, "_refresh_after_model_progression", refresh)
    monkeypatch.setattr(rc, "enabled", lambda: True)
    monkeypatch.setattr(rd, "_STATEMENT_READ", {})
    return calls


def _record(with_ids=("npc:1",), **extra):
    args = {"content": "A word in the kitchen.", "withIds": list(with_ids), "kind": "gossip", **extra}
    assert asyncio.run(ti.do_record_interaction(json.dumps(args), owner="u"))["exit_code"] == 0


def test_a_lie_the_player_tells_is_recorded_as_the_players_claim_on_the_scene(sent):
    rd.note_statement("u", "Dana is after you, I heard it myself.", [_proposal()])
    _record()
    assert sent[0]["statement"] == STATEMENT


def test_a_question_records_the_scene_and_no_claim(sent):
    rd.note_statement("u", "Is Dana after you?", [_proposal()])
    _record()
    assert len(sent) == 1 and "statement" not in sent[0]


def test_a_scene_with_someone_else_or_no_reading_claim_carries_none(sent):
    rd.note_statement("u", "Dana is after you.", [_proposal()])
    _record(with_ids=("npc:3",))
    rd.note_statement("u", "Hello.", [])
    _record()
    assert all("statement" not in c for c in sent)
