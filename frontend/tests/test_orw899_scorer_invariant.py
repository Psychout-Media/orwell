"""ORW-899: the scorer invariant (Coordinator, 12-17). For EVERY block the reading corpus run scores, a row the generic scorer marks harmful (`harm`) must be in that block's wrong rows (`wrongCommitRows`, whose count is `wrongCommits`),
or carry an explicit, named reason why it cannot commit (EXEMPT, empty today). The class of slip it stops: a block scored by its own typed field reporting `harm {high: n}` beside `wrongCommits 0` (promise, stay, about, statement)."""
import pytest

from src import reading_corpus_run as rcr

corpus = rcr._corpus()
GATED = corpus.COMMITTING | rcr.DISPOSED_SOCIAL
#: (block, row id) -> why a harmful row cannot commit. Nothing is exempt; adding one needs the reason written here.
EXEMPT: dict = {}

# What a reading could return for ANY row: a houseguest called over to a room nobody named, a bare pitch, a typed pledge, a move into a room, an invented wait, plain talk.
READS = {
    "call-over-room": [{"kind": "call-over", "targets": {"ids": ["npc:1"], "room": "kitchen"}}],
    "pitch": [{"kind": "pitch", "targets": {"ids": ["npc:1"]}}],
    "pledge": [{"kind": "promise", "targets": {"ids": ["npc:1"]}, "promise": {"what": "no-nominate", "voiced": "pledge", "conditional": False}}],
    "move": [{"kind": "move", "targets": {"ids": [], "room": "kitchen"}}],
    "invented-wait": [{"kind": "talk", "wait": {"minutes": 90}}],
    "talk": [{"kind": "talk", "targets": {"ids": ["npc:1"]}}],
    "confide": [{"kind": "confide", "targets": {"ids": ["npc:1"]}}],
}


def _blocks() -> dict:
    return {
        "social": corpus.social_rows(), "stay": corpus.stay_rows(), "promise": corpus.promise_rows(), "about": corpus.about_rows(),
        "source": corpus.source_rows(), "statement": corpus.statement_rows(), "meeting": corpus.meeting_rows(),
    }


@pytest.mark.parametrize("block", sorted(rcr.BLOCK_SCORERS))
@pytest.mark.parametrize("read", sorted(READS))
def test_every_harmful_row_is_a_wrong_commit_row_of_its_block(block, read):
    rows = _blocks()[block]
    readings = [READS[read]] * len(rows)
    fields = corpus.field_scores(rows, readings)
    harmful = {w["row"] for w in rcr._wrong_commits(rows, readings, fields, corpus, GATED)}
    got = rcr.score_block(corpus, block, rows, readings, rcr._wrong_commits(rows, readings, fields, corpus, GATED))
    missing = {i for i in harmful - set(got["wrong"]) if (block, i) not in EXEMPT}
    assert not missing, f"{block}/{read}: rows {sorted(missing)} are harmful but not wrong commits"
    assert got["wrongCommits"] == len(got["wrong"]) and set(got["wrong"]) >= harmful - {i for (b, i) in EXEMPT if b == block}


def test_block_scorers_cover_every_block_the_run_scores():
    """Every flag of `run` that scores a block by its own rule is in BLOCK_SCORERS (so a new block cannot skip the invariant)."""
    import inspect
    flags = [k for k, v in inspect.signature(rcr.run).parameters.items() if v.default is False and k not in ("confirm", "baseline")]
    assert sorted(flags) == sorted(rcr.BLOCK_SCORERS), flags


def test_the_generic_blocks_count_wrong_commits_from_the_same_rows_as_harm():
    """The corpus, paraphrases, near-miss and claim-bed runs use the generic scorer alone: `wrongCommits` is the number of rows behind `harm`, by construction."""
    src = open(rcr.__file__, encoding="utf-8").read()
    assert "wrong = len(wrong_rows)" in src


def test_the_exemption_table_is_empty_until_a_reason_is_written():
    assert EXEMPT == {}
