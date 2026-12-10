"""ORW-1541: the labelled social-act corpus is well formed, roles only, covers every kind the reading proposes for the social acts, and its scorer tells a good reader from an over-eager or a lazy one.
The live run (the real model over these rows) is the Coordinator's step; here the readers are stand-ins and the schema is checked against the same labels."""
import importlib
import re

importlib.import_module("src.agent_tools")
rc = importlib.import_module("src.reading_call")
import _reading_corpus as corpus  # noqa: E402


def _oracle(row):
    a = row["acts"][0]
    return [{"kind": a["kind"], "targets": {"ids": [], "room": None}, "words": "", "pressed": [], **({"socialKind": a["socialKind"]} if a.get("socialKind") else {})}]


def test_rows_are_well_formed_roles_only_and_cover_every_social_kind():
    rs = corpus.social_rows()
    assert len({r["text"] for r in rs}) == len(rs)
    for r in rs:
        assert r["acts"][0]["kind"] in rc.KINDS, r
        assert r["roles"] == list(dict.fromkeys("Role " + m for m in re.findall(r"Role (Alpha|Bravo|Charlie|Delta|Echo|Foxtrot|Golf|Hotel)", r["text"]))), r
        assert not re.search(r"\b(?!Role\b)[A-Z][a-z]+ (?:Alpha|Bravo)", r["text"])
    firsts = [r["acts"][0]["kind"] for r in rs]
    for k in corpus.SOCIAL_KINDS:
        assert firsts.count(k) >= 4, k
    assert sum(1 for r in rs if r["acts"][0].get("socialKind") == "form-alliance") >= 3
    assert sum(1 for r in rs if r["acts"][0]["kind"] in ("talk", "ask", "promise")) >= 10  # near misses


def test_every_labelled_kind_and_social_kind_is_in_the_reading_schema():
    props = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]
    for r in corpus.social_rows():
        a = r["acts"][0]
        assert a["kind"] in props["kind"]["enum"]
        assert a.get("socialKind") is None or a["socialKind"] in props["socialKind"]["enum"]


def test_the_scorer_passes_a_perfect_reader_and_fails_a_talk_only_one():
    good = corpus.social_score(_oracle)
    assert good["rate"] == 1.0 and good["wrongCommits"] == 0
    lazy = corpus.social_score(lambda r: rc.fallback(r["text"]))
    assert lazy["rate"] < 0.7 and lazy["wrongCommits"] == 0


def test_an_eager_reader_that_calls_everything_an_outing_is_counted_as_wrong_commits():
    eager = corpus.social_score(lambda r: [{"kind": "expose", "targets": {"ids": [], "room": None}, "words": "", "pressed": []}])
    near_misses = [r for r in corpus.social_rows() if r["acts"][0]["kind"] in ("talk", "ask", "promise")]
    assert eager["wrongCommits"] >= len(near_misses) and eager["rate"] < 0.3


def test_the_main_scorer_counts_a_social_act_proposed_for_plain_talk_as_a_wrong_commit():
    def eager(row):
        return [{"kind": "confront", "targets": {"ids": [], "room": None}, "words": "", "pressed": []}]
    s = corpus.score(eager)
    talk_rows = [r for r in corpus.rows() if r["acts"][0]["kind"] == "talk"]
    assert s["wrongCommits"] >= len(talk_rows) > 1


def test_a_social_act_after_the_right_answer_is_a_wrong_commit():
    def read(row):
        return [{"kind": row["acts"][0]["kind"], "targets": {"ids": [], "room": None}, "words": "", "pressed": []},
                {"kind": "confide", "targets": {"ids": [], "room": None}, "words": "", "pressed": []}]
    s = corpus.social_score(read)
    assert s["wrongCommits"] >= 1 and s["correct"] > 0


def test_a_join_or_favour_pitch_proposed_for_a_near_miss_is_a_wrong_commit():
    near = [i for i, r in enumerate(corpus.social_rows()) if r["acts"][0]["kind"] in ("talk", "ask", "promise")]
    for kind in ("join-alliance", "favour", "form-alliance"):
        s = corpus.social_score(lambda row, k=kind: [{"kind": "pitch", "socialKind": k, "targets": {"ids": [], "room": None}, "words": "", "pressed": []}])
        assert set(near) <= set(s["wrong"])


def test_a_social_act_after_a_plain_talk_lead_in_still_scores_as_the_answer():
    def read(row):
        return [{"kind": "talk"}, {"kind": row["acts"][0]["kind"], "socialKind": row["acts"][0].get("socialKind"), "targets": {"ids": [], "room": None}, "words": "", "pressed": []}]
    s = corpus.social_score(read)
    assert s["wrongCommits"] == 0


def test_the_row_scorer_a_run_uses_enforces_the_alliance_subtype_and_later_social_acts():
    rs = corpus.social_rows()
    form = [i for i, r in enumerate(rs) if r["acts"][0].get("socialKind") == "form-alliance"]
    reads = [[{"kind": "talk"}] for _ in rs]
    for i in form:
        reads[i] = [{"kind": "pitch", "socialKind": "join-alliance", "targets": {"ids": [], "room": None}, "words": "", "pressed": []}]
    talk = next(i for i, r in enumerate(rs) if r["acts"][0]["kind"] == "talk")
    reads[talk] = [{"kind": "talk"}, {"kind": "confide", "targets": {"ids": [], "room": None}, "words": "", "pressed": []}]
    s = corpus.social_score_rows(rs, reads)
    assert set(form) <= set(s["wrong"]) and talk in s["wrong"]
    assert all(i not in s["wrong"] or i in form or i == talk for i in range(len(rs)))
