"""ORW-1470 - the converted casting stages (gate re-write call, believability judge and rewrite, genesis slot, photo-brief call) retry a failed call before a
substitute stands, record what is still failing, and put a card the gate left on the floor on the persisted retry list. Fakes only: no model, no network."""
import asyncio
import json

from src import log_rings
from src import orwell_cast_believability as bel
from src import orwell_cast_gate as gate
from src import orwell_cast_genesis as gen
from src import orwell_photo_brief as pb
from src import orwell_retry_policy as rp


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def soft(monkeypatch):
    seen = []
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **kw: seen.append((cls, str(exc), kw)))
    return seen


class FakeGate:
    user = "u"


def test_a_gate_rewrite_call_that_raises_once_is_tried_again(monkeypatch):
    seen = soft(monkeypatch)
    calls = []

    async def rewrite(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("provider blip")
        return {"biography": "ok"}
    assert run(gate._rewrite_call(FakeGate(), rewrite, "npc:1", {}, ["x"])) == {"biography": "ok"}
    assert len(calls) == 2 and [x[2]["outcome"] for x in seen] == [log_rings.OUTCOME_FIXED]  # fixed on the retry: recorded as retried-and-fixed, not open


def test_a_gate_rewrite_call_that_keeps_raising_is_recorded_and_returns_none(monkeypatch):
    seen = soft(monkeypatch)
    calls = []

    async def rewrite(*a, **k):
        calls.append(1)
        raise RuntimeError("down")
    assert run(gate._rewrite_call(FakeGate(), rewrite, "npc:1", {}, ["x"])) is None
    assert len(calls) == 1 + rp.IMMEDIATE_RETRIES + gate.GATE_CALL_BACKOFF_RETRIES  # bounded by the named constants
    assert seen and seen[0][0] == "cast-gate:rewrite-call" and seen[0][2]["item"] == "npc:1"


def test_a_none_reply_from_the_gate_rewrite_is_an_answer_not_a_retry(monkeypatch):
    soft(monkeypatch)
    calls = []

    async def rewrite(*a, **k):
        calls.append(1)
    assert run(gate._rewrite_call(FakeGate(), rewrite, "npc:1", {}, ["x"])) is None and len(calls) == 1


def test_the_unauthored_card_handler_is_registered_with_the_retry_list():
    assert rp._HANDLERS.get(gate.UNAUTHORED_KIND) is gate._redo_unauthored_card


def test_the_judge_call_is_retried_with_the_failure_named(monkeypatch):
    seen = soft(monkeypatch)
    msgs = []

    async def llm(m):
        msgs.append(m)
        if len(msgs) == 1:
            raise RuntimeError("blip")
        return "verdict"
    monkeypatch.setattr(bel, "parse_verdict", lambda text, ids, cands: {} if text == "verdict" else None)
    stats = {}
    flags, _ = run(bel.decide_flags([{"id": "npc:1"}, {"id": "npc:2"}], set(), llm, user="u", stats=stats))
    assert flags == {} and len(msgs) == 2 and stats.get("fallback", 0) == 0
    assert "raised" in msgs[1][-1]["content"].lower() or "failed" in msgs[1][-1]["content"].lower()  # the retry names what went wrong
    assert [x[2]["outcome"] for x in seen] == [log_rings.OUTCOME_FIXED]


def test_a_judge_that_keeps_failing_falls_to_the_deterministic_check_and_says_so(monkeypatch):
    seen = soft(monkeypatch)

    async def llm(m):
        raise RuntimeError("down")
    stats = {}
    run(bel.decide_flags([{"id": "npc:1"}, {"id": "npc:2"}], set(), llm, user="u", stats=stats))
    assert stats["fallback"] == 1
    classes = [s[0] for s in seen]
    assert "cast-believability:judge-call" in classes and "cast-believability:judge" in classes


def test_a_genesis_slot_that_fails_once_is_retried_and_lands(monkeypatch):
    soft(monkeypatch)
    roster = [{"id": "npc:1", "archetype": "comp-beast"}]
    calls = []

    async def llm(messages):
        calls.append(messages[-1]["content"])
        if len(calls) == 1:
            raise RuntimeError("blip")
        return json.dumps({"npcs": [{"id": "npc:1", "vocation": "line cook", "hometown": "Town1, State1"}], "ties": []})
    out = run(gen._gather_chunked_proposal(roster, {"season": "t"}, llm, {"npc:1"}, None, 1, owner="u"))
    assert [n["id"] for n in out["npcs"]] == ["npc:1"] and len(calls) == 2


def test_a_genesis_slot_that_keeps_failing_is_recorded_naming_the_slot(monkeypatch):
    seen = soft(monkeypatch)
    roster = [{"id": "npc:1", "archetype": "comp-beast"}]

    async def llm(messages):
        return "not json at all"
    run(gen._gather_chunked_proposal(roster, {"season": "t"}, llm, {"npc:1"}, None, 1, owner="u"))
    assert [s for s in seen if s[0] == "cast-genesis:slot-failed" and s[2]["item"] == "npc:1"]


def test_a_photo_brief_call_that_raises_once_is_retried_and_one_that_keeps_failing_is_recorded(monkeypatch):
    seen = soft(monkeypatch)
    calls = []

    async def flaky(m):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("blip")
        return '{"a": 1}'
    ledger = []
    assert run(pb._call(flaky, [{"role": "user", "content": "x"}], ledger, "writer")) == {"a": 1} and len(calls) == 2 and [x[2]["outcome"] for x in seen] == [log_rings.OUTCOME_FIXED]

    async def dead(m):
        raise RuntimeError("down")
    ledger, seen[:] = [], []
    assert run(pb._call(dead, [{"role": "user", "content": "x"}], ledger, "writer")) == {} and ledger[-1]["ok"] is False
    assert seen and seen[0][0] == "photo-brief:writer-call"


def test_a_photo_brief_step_that_raises_is_recorded_not_silent(monkeypatch):
    seen = soft(monkeypatch)

    async def boom(user):
        raise RuntimeError("roster gone")
    monkeypatch.setattr(pb, "_roster_cards", boom)
    prompts = [{"houseguestId": "npc:1", "prompt": "p"}]
    assert run(pb.apply_briefs(prompts, "u")) == prompts
    assert seen and seen[0][0] == "photo-brief:apply-failed"


def _handler_world(monkeypatch, *, state, unauthored, backfill):
    from src import orwell_cast_authoring as A, orwell_engine
    from routes import orwell_routes as R

    async def get_state(user=None):
        return state
    monkeypatch.setattr(orwell_engine, "get_game_state", get_state)
    monkeypatch.setattr(R, "roster_cards", lambda s, u: [{"id": "npc:1"}])
    monkeypatch.setattr(A, "unauthored_ids", lambda u, cards, include_look=False: list(unauthored))
    calls = []

    async def fake_backfill(ids, user):
        calls.append(list(ids))
        return backfill
    monkeypatch.setattr(A, "backfill_unauthored", fake_backfill)
    return calls


def test_the_unauthored_handler_ends_when_the_game_is_gone(monkeypatch):
    calls = _handler_world(monkeypatch, state={"started": False}, unauthored=["npc:1"], backfill=1)
    try:
        run(gate._redo_unauthored_card("u", "npc:1", {}))
        raise AssertionError("expected Obsolete")
    except rp.Obsolete:
        pass
    assert calls == []


def test_the_unauthored_handler_does_nothing_when_another_route_already_authored_the_card(monkeypatch):
    calls = _handler_world(monkeypatch, state={"started": True}, unauthored=[], backfill=1)
    run(gate._redo_unauthored_card("u", "npc:1", {}))
    assert calls == []                                          # no second model spend for a card that is already right


def test_the_unauthored_handler_backfills_and_fails_until_the_card_is_authored(monkeypatch):
    calls = _handler_world(monkeypatch, state={"started": True}, unauthored=["npc:1"], backfill=1)
    run(gate._redo_unauthored_card("u", "npc:1", {}))
    assert calls == [["npc:1"]]
    _handler_world(monkeypatch, state={"started": True}, unauthored=["npc:1"], backfill=0)
    try:
        run(gate._redo_unauthored_card("u", "npc:1", {}))
        raise AssertionError("expected RetryFailure")
    except rp.RetryFailure as e:
        assert e.reason == "still-unauthored"
