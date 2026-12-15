"""ORW-1603 (slice 3): the labelled stay-plea rows are well formed, roles only, and the scorer tells a good reader from an eager or a lazy one. The live run (the real model over these rows) rides the reading-corpus trigger on dev;
here the readers are stand-ins. Roles only."""
import importlib
import re

importlib.import_module("src.agent_tools")
rc = importlib.import_module("src.reading_call")
import _reading_corpus as corpus  # noqa: E402


def _read(row, flag):
    return [{"kind": "talk", "targets": {"ids": [], "room": None}, "words": "", "pressed": [], **({"asksToStay": True} if flag else {})}]


def test_rows_are_well_formed_roles_only_and_balanced():
    rs = corpus.stay_rows()
    assert len(rs) == 20 and len({r["text"] for r in rs}) == 20
    for r in rs:
        assert r["acts"] == [{"kind": "talk"}] and isinstance(r["asksToStay"], bool), r
        assert r["roles"] == list(dict.fromkeys("Role " + m for m in re.findall(r"Role (Alpha|Bravo|Charlie|Delta|Echo|Foxtrot|Golf|Hotel)", r["text"]))), r
        assert not re.search(r"\b(?!Role\b)[A-Z][a-z]+ (?:Alpha|Bravo|Charlie|Delta)", r["text"] + r.get("world", ""))
    assert sum(r["asksToStay"] for r in rs) == 8 and sum(not r["asksToStay"] for r in rs) == 12
    assert sum(1 for r in rs if r.get("world")) >= 12  # most rows carry the break-in context (who asked, who the partner is)


def test_the_flag_the_rows_label_is_in_the_reading_schema():
    props = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]
    assert props["asksToStay"]["type"] == "boolean"


def test_the_scorer_passes_a_perfect_reader_and_counts_lazy_and_eager_ones():
    good = corpus.stay_score(lambda r: _read(r, r["asksToStay"]))
    assert good["rate"] == 1.0 and good["wrongCommits"] == 0 and good["missed"] == []
    lazy = corpus.stay_score(lambda r: _read(r, False))
    assert lazy["wrongCommits"] == 0 and len(lazy["missed"]) == 8 and lazy["rate"] == 12 / 20
    eager = corpus.stay_score(lambda r: _read(r, True))
    assert eager["wrongCommits"] == 12 and eager["missed"] == []


def test_a_flag_on_a_later_proposal_still_counts():
    rs = corpus.stay_rows()
    reads = [[{"kind": "talk"}, {"kind": "other", "asksToStay": True}] for _ in rs]
    assert corpus.stay_score_rows(rs, reads)["wrongCommits"] == 12
