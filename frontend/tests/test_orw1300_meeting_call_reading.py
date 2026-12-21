"""ORW-1300 (the meeting call, slice 1): the reading proposes a typed meeting call; the engine does NOT act on it yet (the word read still decides).

Stubbed reader and engine; roles only; no real model is called."""
import asyncio
import importlib
import json

importlib.import_module("src.agent_tools")
rc = importlib.import_module("src.reading_call")
rd = importlib.import_module("src.reading_dispose")
rcr = importlib.import_module("src.reading_corpus_run")

import _reading_corpus as corpus  # noqa: E402

ROSTER = {"npc:1": "Role Alpha", "npc:2": "Role Bravo", "npc:3": "Role Charlie"}


def _raw(*props):
    return [{"name": rc.TOOL_NAME, "arguments": {"proposals": list(props)}}]


def _mc(**extra):
    return {"kind": "meeting-call", "words": "x", "sure": True, **extra}


def test_the_kind_is_offered_game_changing_and_defined_by_meaning():
    enum = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]["kind"]["enum"]
    assert "meeting-call" in enum and "meeting-call" in rc.GAME_CHANGING
    sysmsg = rc.build_messages("x", roster=ROSTER, rooms=["living-room"], here="kitchen")[0]["content"]
    assert "meeting-call:" in sysmsg and "whole house" in sysmsg


def test_validate_keeps_a_typed_claim_with_ids_on_the_roster():
    got = rc.validate(_raw(_mc(meeting={"accused": "npc:2", "claim": "going-after", "object": "npc:3"})), roster=ROSTER, rooms=[])
    assert got[0]["kind"] == "meeting-call" and got[0]["meeting"] == {"accused": "npc:2", "claim": "going-after", "object": "npc:3"}


def test_a_gathering_with_no_claim_has_an_empty_meeting_and_a_broken_claim_is_dropped_to_one():
    assert rc.validate(_raw(_mc()), roster=ROSTER, rooms=[])[0]["meeting"] == {}
    for bad in ({"accused": "npc:9", "claim": "going-after"}, {"accused": "npc:2", "claim": "made-up"}, {"accused": "npc:2", "claim": "going-after", "object": "npc:2"}, {"claim": "targets-you"}):
        assert rc.validate(_raw(_mc(meeting=bad)), roster=ROSTER, rooms=[])[0]["meeting"] == {}


def test_an_unsure_call_is_plain_talk():
    got = rc.validate(_raw(_mc(sure=False, meeting={"accused": "npc:2", "claim": "targets-you"})), roster=ROSTER, rooms=[])
    assert got[0]["kind"] == "talk" and got[0]["unsure"] == "meeting-call" and "meeting" not in got[0]


def test_the_engine_is_not_handed_the_meeting_call_yet():
    assert "meeting-call" in rd._NO_ACT


def test_the_corpus_block_is_labelled_roles_only_with_calls_pleas_and_near_misses():
    rows = corpus.meeting_rows()
    calls = [r for r in rows if r["meeting"]]
    pleas = [r for r in rows if r["meeting"] == {}]
    nulls = [r for r in rows if r["meeting"] is None]
    assert len(calls) >= 10 and len(pleas) >= 5 and len(nulls) >= 15
    assert {r["meeting"]["claim"] for r in calls if "claim" in r["meeting"]} == set(rc.MEETING_CLAIM_KINDS)
    assert "Role " in json.dumps(rows)


def _read_as_labelled(r):
    want = r["meeting"]
    if want is None:
        return [{"kind": "talk", "targets": {"ids": [], "room": None}, "words": "x", "pressed": []}]
    return [{"kind": "meeting-call", "targets": {"ids": [], "room": None}, "words": "x", "pressed": [], "meeting": dict(want)}]


def test_a_perfect_reader_scores_all_and_a_commit_on_a_near_miss_is_a_wrong_commit():
    sc = corpus.meeting_score(_read_as_labelled)
    assert sc["rate"] == 1.0 and sc["wrongCommits"] == 0 and sc["missed"] == []
    rows = corpus.meeting_rows()
    null_i = next(i for i, r in enumerate(rows) if r["meeting"] is None)

    def eager(r):
        return _read_as_labelled({"meeting": {}}) if r is rows[null_i] else _read_as_labelled(r)
    bad = corpus.meeting_score_rows(rows, [eager(r) for r in rows])
    assert bad["wrong"] == [null_i]


def test_a_wrong_accused_or_claim_is_a_wrong_commit_and_a_missed_call_is_not():
    rows = corpus.meeting_rows()
    i = next(i for i, r in enumerate(rows) if r["meeting"])
    props = [_read_as_labelled(r) for r in rows]
    props[i] = [{"kind": "meeting-call", "targets": {"ids": [], "room": None}, "words": "x", "pressed": [], "meeting": {"accused": "npc:6", "claim": rows[i]["meeting"]["claim"]}}]
    assert corpus.meeting_score_rows(rows, props)["wrong"] == [i]
    props[i] = _read_as_labelled({"meeting": None})
    sc = corpus.meeting_score_rows(rows, props)
    assert sc["wrongCommits"] == 0 and sc["missed"] == [i]


def test_a_table_call_keeps_the_houseguest_and_drops_everything_else():
    """ORW-57: a secret laid on the table is typed ({table, accused}); the engine picks the fact. A guess, an unknown id, or a claim beside it is no table."""
    got = rc.validate(_raw(_mc(meeting={"table": True, "accused": "npc:2"})), roster=ROSTER, rooms=[])
    assert got[0]["kind"] == "meeting-call" and got[0]["meeting"] == {"table": True, "accused": "npc:2"}
    for bad in ({"table": True}, {"table": True, "accused": "npc:9"}, {"table": True, "accused": "npc:2", "claim": "going-after"}, {"table": "yes", "accused": "npc:2"}):
        assert rc.validate(_raw(_mc(meeting=bad)), roster=ROSTER, rooms=[])[0]["meeting"] == {}
    unsure = rc.validate(_raw(_mc(sure=False, meeting={"table": True, "accused": "npc:2"})), roster=ROSTER, rooms=[])
    assert unsure[0]["kind"] == "talk" and "meeting" not in unsure[0]


def test_the_schema_offers_table_and_only_accused_is_required():
    m = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]["meeting"]
    assert "table" in m["properties"] and m["required"] == ["accused"]


def test_the_corpus_has_table_rows_and_near_misses_for_them():
    rows = corpus.meeting_rows()
    tables = [r for r in rows if r["meeting"] and r["meeting"].get("table")]
    assert len(tables) >= 5
    near = [r for r in rows if r["meeting"] is None and any(w in r["text"].lower() for w in ("secret", "know", "learned", "hiding")) and "Role" in r["text"]]
    assert len(near) >= 4


def test_a_table_row_read_as_a_plain_plea_or_a_claim_is_a_wrong_commit():
    """ORW-57: the score compares the whole typed meeting, so a model that drops the table flag is counted wrong, not right."""
    rows = [r for r in corpus.meeting_rows() if r["meeting"] and r["meeting"].get("table")]
    as_plea = [[{"kind": "meeting-call", "meeting": {}}] for _ in rows]
    as_claim = [[{"kind": "meeting-call", "meeting": {"accused": r["meeting"]["accused"], "claim": "lying-about"}}] for r in rows]
    exact = [[{"kind": "meeting-call", "meeting": dict(r["meeting"])}] for r in rows]
    assert corpus.meeting_score_rows(rows, as_plea)["wrongCommits"] == len(rows)
    assert corpus.meeting_score_rows(rows, as_claim)["wrongCommits"] == len(rows)
    assert corpus.meeting_score_rows(rows, exact)["wrongCommits"] == 0
