"""ORW-1699 part 2: the player's denial of a claim about themself is read from the MEANING of the message (the turn reading): a typed `deniesClaim` flag on a talk, confide or confront aimed at ONE houseguest becomes the statement
`{to, denies: true}`; nothing else crosses; the schema offers it with meaning, no phrase list and no sample line. Roles only; no model call."""
import importlib

import pytest

from src import reading_call as rc
from src import reading_dispose as rd

al = importlib.import_module("src.agent_loop")
ROSTER = {"npc:1": "A", "npc:2": "B", "npc:3": "C"}


def _proposal(**extra):
    return {"kind": "talk", "targets": {"ids": ["npc:1"]}, "words": "x", "sure": True, "deniesClaim": True, **extra}


def _parse(proposals):
    return rc.validate([{"name": rc.TOOL_NAME, "arguments": {"proposals": proposals}}], roster=ROSTER, rooms=[])


def test_the_schema_offers_the_flag_with_meaning_not_a_phrase_list():
    d = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]["deniesClaim"]
    assert d["type"] == "boolean" and "leave it out" in d["description"].lower()
    assert "e.g." not in d["description"] and '"' not in d["description"]


@pytest.mark.parametrize("kind", ["talk", "confide", "confront"])
def test_a_denial_aimed_at_one_houseguest_becomes_the_statement(kind):
    assert _parse([_proposal(kind=kind)])[0]["statement"] == {"to": "npc:1", "denies": True}


@pytest.mark.parametrize("extra", [{"deniesClaim": False}, {"deniesClaim": "yes"}, {"deniesClaim": None}, {"sure": False}, {"kind": "expose"}, {"kind": "trade"},
                                   {"targets": {"ids": ["npc:1", "npc:2"]}}, {"targets": {"ids": []}}, {"targets": {"ids": ["npc:9"]}}])
def test_anything_else_records_no_denial(extra):
    assert "statement" not in _parse([_proposal(**extra)])[0]


def test_a_told_claim_is_never_replaced_by_a_denial():
    st = {"to": "npc:1", "about": "npc:2", "kind": "targets-you", "toldAsFact": True}
    assert _parse([_proposal(statement=st)])[0]["statement"] == {"to": "npc:1", "about": "npc:2", "kind": "targets-you"}


def test_the_validator_keeps_only_the_closed_shape_for_a_listener_in_the_scene():
    scene, roster = ["npc:1"], ["npc:1", "npc:2"]
    assert al._validate_statement({"to": "npc:1", "denies": True, "kind": "going-after", "about": "npc:2"}, scene, roster) == {"to": "npc:1", "denies": True}
    assert al._validate_statement({"to": "npc:2", "denies": True}, scene, roster) is None
    assert al._validate_statement({"to": "npc:1", "denies": True, "retracts": True}, scene, roster) is None
    assert al._validate_statement({"to": "npc:1", "denies": False}, scene, roster) is None


def test_the_reading_statement_reaches_the_scene_belt_as_a_denial():
    props = _parse([_proposal()])
    rd.note_statement("u", "that is not what happened", props)
    read = rd.statement_read("u", ["npc:1"])
    assert read == {"to": "npc:1", "denies": True}
    assert al._validate_statement(read, ["npc:1"], []) == {"to": "npc:1", "denies": True}
    assert rd.statement_read("u", ["npc:2"]) is None  # a listener outside the scene being recorded


def test_the_corpus_carries_denials_and_the_near_misses_that_catch_wrong_commits():
    from tests._reading_corpus import statement_rows, statement_score_rows
    rs = statement_rows()
    denials = [i for i, r in enumerate(rs) if (r["statement"] or {}).get("denies")]
    assert len(denials) >= 8 and all(set(rs[i]["statement"]) == {"to", "denies"} for i in denials)
    near = [i for i, r in enumerate(rs) if not r["statement"] and r["note"] and i >= min(denials)]
    assert len(near) >= 8
    right = [[{"statement": dict(r["statement"])}] if r["statement"] else [] for r in rs]
    assert statement_score_rows(rs, right)["rate"] == 1.0
    bad = [list(x) for x in right]
    bad[near[0]] = [{"statement": {"to": "npc:1", "denies": True}}]  # a denial committed on a near miss
    bad[denials[0]] = [{"statement": {"to": "npc:6", "denies": True}}]  # a denial aimed at the wrong holder
    assert statement_score_rows(rs, bad)["wrong"] == sorted({near[0], denials[0]})
