"""ORW-1604: the reading carries WHOM a private word is about, as a typed id the model reads by meaning; the engine gets it with the ask. The labelled rows (8 real asks with a subject, 12 near misses) are well formed
and the scorer tells a good reader from an eager or a lazy one; the live run (the real model over these rows) rides the reading-corpus trigger. Roles only."""
import asyncio
import importlib
import re

importlib.import_module("src.agent_tools")
rc = importlib.import_module("src.reading_call")
rd = importlib.import_module("src.reading_dispose")
import _reading_corpus as corpus  # noqa: E402

ROSTER = {f"npc:{i + 1}": f"Role {g}" for i, g in enumerate(["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot"])}


def _read(row, about):
    return [{"kind": "call-over", "targets": {"ids": ["npc:1"], "room": None}, "words": "", "pressed": [], "private": True, **({"privateAbout": about} if about else {})}]


def test_rows_are_well_formed_roles_only_and_balanced():
    rs = corpus.about_rows()
    assert len(rs) == 20 and len({r["text"] for r in rs}) == 20
    for r in rs:
        assert r["acts"] == [{"kind": "call-over"}]
        assert r["privateAbout"] is None or r["privateAbout"] in ROSTER
        assert r["roles"] == list(dict.fromkeys("Role " + m for m in re.findall(r"Role (Alpha|Bravo|Charlie|Delta|Echo|Foxtrot)", r["text"]))), r
        assert not re.search(r"\b(?!Role\b)[A-Z][a-z]+ (?:Alpha|Bravo|Charlie|Delta)", r["text"])
        if r["privateAbout"]:
            assert ROSTER[r["privateAbout"]] in r["roles"]
    assert sum(bool(r["privateAbout"]) for r in rs) == 8 and sum(not r["privateAbout"] for r in rs) == 12


def test_the_scorer_passes_a_perfect_reader_and_counts_lazy_eager_and_wrong_ones():
    good = corpus.about_score(lambda r: _read(r, r["privateAbout"]))
    assert good["rate"] == 1.0 and good["wrongCommits"] == 0 and good["missed"] == []
    lazy = corpus.about_score(lambda r: _read(r, None))
    assert lazy["wrongCommits"] == 0 and len(lazy["missed"]) == 8 and lazy["rate"] == 12 / 20
    eager = corpus.about_score(lambda r: _read(r, "npc:6"))
    assert eager["wrongCommits"] >= 12 and eager["missed"] == []
    wrong_one = corpus.about_score(lambda r: _read(r, "npc:6" if r["privateAbout"] else None))
    assert wrong_one["wrongCommits"] == sum(1 for r in corpus.about_rows() if r["privateAbout"] and r["privateAbout"] != "npc:6")


def test_the_field_is_in_the_reading_schema_and_only_a_roster_id_other_than_the_one_asked_is_kept():
    props = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]
    assert props["privateAbout"]["type"] == "string"
    def read(about, ids=("npc:1",), private=True, kind="call-over"):
        raw = [{"name": rc.TOOL_NAME, "arguments": {"proposals": [{"kind": kind, "targets": {"ids": list(ids)}, "words": "w", "private": private, "privateAbout": about}]}}]
        return rc.validate(raw, roster=ROSTER, rooms=["kitchen"])
    assert read("npc:3")[0]["privateAbout"] == "npc:3"
    assert "privateAbout" not in read("npc:1")[0], "never the one asked"
    assert "privateAbout" not in read("npc:99")[0], "never an id that is not in the roster"
    assert "privateAbout" not in read("Role Charlie")[0], "never a name"
    assert "privateAbout" not in read("npc:3", private=False)[0], "only on a private ask"
    assert "privateAbout" not in read("npc:3", kind="talk")[0], "only on a move or call-over"


def test_dispose_hands_the_engine_the_id_with_the_ask():
    props = _read(None, "npc:3")
    assert rd.private_about(props, roster=ROSTER, alone_with="npc:1") == ["npc:3"]
    assert rd.private_about(_read(None, None), roster=ROSTER, alone_with="npc:1") == []
    assert rd.private_about(_read(None, "npc:1"), roster=ROSTER, alone_with="npc:1") == []


def test_the_private_about_meaning_never_makes_a_kept_out_houseguest_the_subject():
    """ORW-1604 dev about rows 13, 14, 18: a houseguest named only to be kept from the talk, said to know already, or declined as a topic is not what the word is about."""
    from src import reading_call as rc
    d = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]["privateAbout"]["description"]
    assert "wants to talk ABOUT with the one asked" in d and "in order NOT to speak of them" in d and "never set to" in d and "not whose name is in the sentence" in d  # ORW-1604 row 18 flicker: read what the player wants to speak of, a name that is there to exclude is never the subject


def test_a_wrong_commit_row_carries_the_act_the_reading_returned():
    from tests._reading_corpus import about_score_rows, about_rows
    rs = about_rows()
    i = next(k for k, r in enumerate(rs) if r["privateAbout"] is None)
    props = [[] for _ in rs]
    props[i] = [{"kind": "call-over", "private": True, "privateAbout": "npc:4", "targets": {"ids": ["npc:2"]}}]
    sc = about_score_rows(rs, props)
    assert sc["wrong"] == [i] and sc["wrongActs"][i] == [{"kind": "call-over", "private": True, "privateAbout": "npc:4", "ids": ["npc:2"]}]
