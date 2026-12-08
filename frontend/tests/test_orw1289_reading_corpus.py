"""ORW-1289 (TC-3.1 criterion 2): the labelled corpus is well formed, names no houseguest, covers every kind that commits, and its scorer can tell a good reader from a bad one. The live accuracy run (the real model
over these 200) is a separate step on the dev box; here the readers are stand-ins. Roles only."""
import importlib
import re

importlib.import_module("src.agent_tools")
rc = importlib.import_module("src.reading_call")
import _reading_corpus as corpus  # noqa: E402

ROLES = r"Role (?:Alpha|Bravo|Charlie|Delta|Echo|Foxtrot|Golf|Hotel)"


def test_two_hundred_rows_with_valid_labels():
    rs = corpus.rows()
    assert len(rs) == 200
    assert len({r["text"] for r in rs}) == 200
    for r in rs:
        assert r["text"].strip() and r["acts"], r
        for a in r["acts"]:
            assert a["kind"] in rc.KINDS, a
            if "to" in a:
                assert a["to"] in r["roles"], r
        assert r["roles"] == list(dict.fromkeys("Role " + m for m in re.findall(r"Role (Alpha|Bravo|Charlie|Delta|Echo|Foxtrot|Golf|Hotel)", r["text"]))), r


def test_no_houseguest_name_is_left_in_a_row():
    names = {"Eva", "Spencer", "Mateo", "Elena", "Nolan", "Jamal", "Kristin", "Aisha", "Lisa", "Roman", "Camila", "Nikhil", "Lara", "Joseph", "Cole", "Cody", "Trey", "Sonia", "Kayla", "Nora", "Emilio",
             "Lesly", "Olivia", "Jordan", "Chad", "Summer", "Troy", "Fiona", "Dre", "Robert", "Kyle", "Mariana", "Nadia", "Valentina", "Layla", "Abel", "Paige", "Megan", "Maya", "Desi", "Marisol", "Morgan", "Casey"}
    for r in corpus.rows():
        assert not (names & set(re.findall(r"\b[A-Z][a-z]+\b", r["text"]))), r["text"]


def test_every_committing_kind_and_the_main_rooms_are_covered():
    rs = corpus.rows()
    firsts = [r["acts"][0]["kind"] for r in rs]
    for k in ("move", "search", "bed", "advance", "call-over", "talk", "ask", "pitch", "promise", "other"):
        assert firsts.count(k) >= 3, k
    assert {a["room"] for r in rs for a in r["acts"] if a.get("room")} >= {"kitchen", "backyard", "diary-room", "living-room", "hoh-room"}


def _oracle(row):
    a = row["acts"][0]
    return [{"kind": a["kind"], "targets": {"ids": [], "room": a.get("room")}, "words": "", "pressed": []}]


def test_the_scorer_passes_a_perfect_reader_and_fails_a_talk_only_one():
    good = corpus.score(_oracle)
    assert good["rate"] == 1.0 and good["wrongCommits"] == 0
    lazy = corpus.score(lambda r: rc.fallback(r["text"]))
    assert lazy["rate"] < 0.98 and lazy["correct"] < 200


def test_a_reader_that_commits_a_wrong_move_is_counted():
    def eager(row):  # proposes a kitchen move for everything
        return [{"kind": "move", "targets": {"ids": [], "room": "kitchen"}, "words": "", "pressed": []}]
    s = corpus.score(eager)
    assert s["wrongCommits"] > 1 and s["rate"] < 0.98
