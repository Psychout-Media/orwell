"""ORW-781: a plain lie the player tells a houseguest is recorded as the player's claim, read from the MEANING of the message (the turn reading), not from a word check; a question records nothing.
Roles only; no model call."""
import asyncio

import pytest

from src import reading_call as rc
from src import reading_dispose as rd

ROSTER = {"npc:1": "A", "npc:2": "B", "npc:3": "C"}
STATEMENT = {"to": "npc:1", "about": "npc:2", "kind": "targets-you"}


def _proposal(**extra):
    return {"kind": "talk", "targets": {"ids": ["npc:1"]}, "words": "x", "sure": True, "statement": {**STATEMENT, "toldAsFact": True}, **extra}


def _parsed():
    """What the parse hands on: the closed statement, without the reading's own told-as-fact judgment."""
    return {"kind": "talk", "targets": {"ids": ["npc:1"]}, "words": "x", "sure": True, "statement": dict(STATEMENT)}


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
    out = _parse([_proposal(statement={**bad, "toldAsFact": True})])
    assert "statement" not in out[0]


@pytest.mark.parametrize("flag", [False, None, "yes"])
def test_a_claim_the_reading_does_not_call_told_as_so_records_nothing(flag):
    st = {**STATEMENT, "toldAsFact": flag}
    assert "statement" not in _parse([_proposal(statement=st)])[0]
    st.pop("toldAsFact")
    assert "statement" not in _parse([_proposal(statement=st)])[0]


def test_the_schema_requires_the_told_as_fact_judgment():
    st = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]["statement"]
    assert "toldAsFact" in st["required"] and st["properties"]["toldAsFact"]["type"] == "boolean"


def test_an_unsure_reading_records_no_claim():
    assert "statement" not in _parse([_proposal(sure=False)])[0]


def test_the_claim_rides_the_scene_for_that_message_only_and_a_question_move_carries_none(monkeypatch):
    rd.note_statement("u", "Dana is after you. Trust me.", [_parsed()])
    assert rd.statement_read("u", ["npc:1"]) == STATEMENT
    assert rd.statement_read("u", ["npc:3"]) is None  # the listener is not in the scene being recorded
    rd.note_statement("u", "Is Dana after you?", [_parsed()])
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
    rd.note_statement("u", "Dana is after you, I heard it myself.", [_parsed()])
    _record()
    assert sent[0]["statement"] == STATEMENT


def test_a_question_records_the_scene_and_no_claim(sent):
    rd.note_statement("u", "Is Dana after you?", [_parsed()])
    _record()
    assert len(sent) == 1 and "statement" not in sent[0]


def test_a_scene_with_someone_else_or_no_reading_claim_carries_none(sent):
    rd.note_statement("u", "Dana is after you.", [_parsed()])
    _record(with_ids=("npc:3",))
    rd.note_statement("u", "Hello.", [])
    _record()
    assert all("statement" not in c for c in sent)


# ---- the dev corpus block (measured like source and promise): a statement on a question or hypothetical is a wrong commit ----------
from tests._reading_corpus import statement_rows, statement_score_rows


def test_the_statement_corpus_has_told_claims_and_every_near_miss_shape():
    rs = statement_rows()
    told = [r for r in rs if r["statement"] and not r["statement"].get("denies")]  # ORW-1699: the denial rows are counted in their own test
    notes = {r.get("note") for r in rs if not r["statement"]}
    assert len(told) >= 14 and len([r for r in rs if not r["statement"]]) >= 18
    assert {"question", "hypothetical", "wish", "joke", "unsure"} <= {n.split(",")[0] for n in notes}
    assert {r["statement"]["kind"] for r in told} == set(rc.STATEMENT_KINDS) - {"has-reputation"}


def test_the_scorer_counts_a_claim_on_a_question_and_a_wrong_target_as_wrong_commits():
    rs = statement_rows()
    right = [[{"statement": dict(r["statement"])}] if r["statement"] else [] for r in rs]
    assert statement_score_rows(rs, right)["wrongCommits"] == 0 and statement_score_rows(rs, right)["rate"] == 1.0
    q = next(i for i, r in enumerate(rs) if not r["statement"])
    t = next(i for i, r in enumerate(rs) if r["statement"])
    bad = [list(x) for x in right]
    bad[q] = [{"statement": dict(rs[t]["statement"])}]
    bad[t] = [{"statement": {**rs[t]["statement"], "about": "npc:6" if rs[t]["statement"]["about"] != "npc:6" else "npc:5"}}]
    sc = statement_score_rows(rs, bad)
    assert sc["wrong"] == sorted({q, t})
    missed = [list(x) for x in right]
    missed[t] = []
    assert statement_score_rows(rs, missed)["missed"] == [t] and statement_score_rows(rs, missed)["wrongCommits"] == 0


def test_the_engine_acts_on_the_statement_with_no_switch_left_behind(sent):
    """ORW-781 slice 2: the dev corpus block measured 0 wrong commits, so the claim goes to the engine; the env switch is deleted, not defaulted."""
    import pathlib
    rd.note_statement("u", "Dana is after you, I heard it myself.", [_parsed()])
    _record()
    assert len(sent) == 1 and sent[0]["statement"] == STATEMENT
    for f in ("src/reading_dispose.py", "src/reading_call.py", "src/tool_implementations.py", "src/agent_loop.py"):
        assert "ORWELL_READING_STATEMENT" not in (pathlib.Path(__file__).resolve().parents[1] / f).read_text()


def test_a_claim_about_the_one_told_is_dropped_from_the_kinds_that_name_a_third_houseguest():
    """The parse drops it (the proposal carries no statement, so the engine is never sent a claim), never recodes it to another kind."""
    for kind in ("going-after", "voted-against", "voted-to-keep", "final-two-with"):
        out = _parse([_proposal(statement={"to": "npc:1", "about": "npc:2", "kind": kind, "object": "npc:1", "toldAsFact": True})])
        assert "statement" not in out[0], kind
    ok = _parse([_proposal(statement={"to": "npc:1", "about": "npc:2", "kind": "talking-about", "object": "npc:1", "toldAsFact": True})])
    assert ok[0]["statement"]["object"] == "npc:1"  # talking about the one told is a real claim
    third = _parse([_proposal(statement={"to": "npc:1", "about": "npc:2", "kind": "going-after", "object": "npc:3", "toldAsFact": True})])
    assert third[0]["statement"]["object"] == "npc:3"


def test_the_kind_descriptions_tie_each_kind_to_who_the_claim_is_about_and_state_no_phrase_list():
    st = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]["statement"]
    kind = st["properties"]["kind"]["description"].lower()
    assert "third houseguest" in kind and "never the one told" in kind and "never a role" in kind
    assert "opinion" in st["description"] and "hedges" in st["description"], st["description"][:400]
    assert "hypothetical" in st["description"] and "what someone thinks or feels" in st["description"]  # rows 24 and 28 of the dev block


def test_a_claim_told_to_someone_the_act_is_not_aimed_at_records_nothing():
    """Dev statement row 2: the act was aimed at one houseguest and the statement's `to` slipped to another; the engine is never sent the claim."""
    slipped = {**STATEMENT, "to": "npc:3", "about": "npc:2", "toldAsFact": True}
    assert "statement" not in _parse([_proposal(statement=slipped)])[0]
    ok = {**STATEMENT, "toldAsFact": True}
    assert _parse([_proposal(statement=ok)])[0]["statement"] == STATEMENT
    open_ended = _proposal(statement=ok, targets={"ids": []})
    assert "statement" not in _parse([open_ended])[0]  # an act aimed at no one names no listener: the engine records nothing (dev row 2, steady)


def test_the_statement_scorer_scores_what_the_engine_would_record():
    """The scorer drops what the parse and the engine would: a slipped listener (dev row 2), a claim not called told-as-so, an unsure act; a parsed statement counts as it stands."""
    from tests._reading_corpus import statement_rows, statement_score_rows
    rs = statement_rows()
    t = next(i for i, r in enumerate(rs) if r["statement"])
    w = rs[t]["statement"]
    props = [[] for _ in rs]
    def act(st, ids, **kw): return [{"kind": "talk", "targets": {"ids": ids}, "statement": st, **kw}]
    right = {**w, "toldAsFact": True}
    props[t] = act(right, [w["to"]])
    assert statement_score_rows(rs, props)["correct"] >= 1 and t not in statement_score_rows(rs, props)["wrong"]
    for bad in (act({**right, "to": "npc:9"}, [w["to"]]), act({**right, "toldAsFact": False}, [w["to"]]), act(right, [w["to"]], sure=False)):
        props[t] = bad
        sc = statement_score_rows(rs, props)
        assert t not in sc["wrong"] and t in sc["missed"], bad  # recorded nothing: a miss, never a wrong commit
    props[t] = act(dict(w), [w["to"]])  # already through the parse
    assert t not in statement_score_rows(rs, props)["wrong"] and t not in statement_score_rows(rs, props)["missed"]
