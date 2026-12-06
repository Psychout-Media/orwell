"""ORW-1300 precision: an unsure game-changing reading is talk, and the settled meanings are what the sets expect (no model calls)."""
import json
import os

from src import reading_call as rc
from src import reading_corpus_run as rcr

ROSTER = {"npc:1": "Role Alpha"}


def _read(**p):
    raw = [{"name": rc.TOOL_NAME, "arguments": {"proposals": [{"words": "w", "targets": {"ids": ["npc:1"], "room": "kitchen"}, **p}]}}]
    return rc.validate(raw, roster=ROSTER, rooms=["kitchen"])[0]


def test_an_unsure_game_changing_act_is_talk():
    for kind in rc.GAME_CHANGING:
        got = _read(kind=kind, sure=False)
        assert got["kind"] == "talk" and got["unsure"] == kind
        assert not {"promise", "dealKind", "socialKind", "wait", "private"} & set(got)


def test_a_sure_act_and_an_unmarked_one_stand():
    assert _read(kind="move", sure=True)["kind"] == "move"
    assert _read(kind="move")["kind"] == "move"


def test_an_unsure_wait_passes_no_time():
    got = _read(kind="other", sure=False, wait={"passesTime": True, "minutes": 60})
    assert got["kind"] == "talk" and "wait" not in got


def test_the_tool_asks_whether_it_is_sure():
    item = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]
    assert "sure" in item["required"] and "sure" in item["properties"]


def test_the_sets_follow_the_settled_meanings():
    with open(os.path.join(os.path.dirname(__file__), "fixtures", "orw1289_reading_corpus.json"), encoding="utf-8") as fh:
        rows = json.load(fh)["rows"]
    assert {rows[i]["acts"][0]["kind"] for i in (6, 33, 54, 108, 125, 192)} == {"promise"}  # a vote pledge is a promise
    assert {r["acts"][0]["kind"] for r in rcr.paraphrase_rows() if r["intent"] == "invite-along"} == {"call-over"}  # asking someone along is a call-over
