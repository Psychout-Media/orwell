"""ORW-835 (confide) - a model-driven confide the ENGINE REFUSED (null: an unknown / departed houseguest; or an error) recorded nothing, so the omission remains: the confide belt may run
once more that turn, but never for the houseguest the engine just refused. `{disclosed:false}` is a TAKEN, normal result (the engine rolled and kept the secret) and still stands the belt down.
Real `stream_agent_loop` + the stateful stand-in of `_orw835_harness`. Telemetry stays success-gated. Roles only."""
import pytest

import _orw835_harness as h


@pytest.fixture(autouse=True)
def _reading_call_off(monkeypatch):
    """ORW-1300: these tests script the narrator's own turn with a stub model, which is the reading-call-off (rollback) path."""
    monkeypatch.setenv("ORWELL_READING_CALL", "0")


@pytest.fixture(autouse=True)
def _reset():
    h.reset_loop_state()
    yield


def _go(monkeypatch, **kw):
    return h.drive(monkeypatch, belt="confide", **kw)


def test_a_refused_model_confide_leaves_the_belt_armed_for_another_houseguest(monkeypatch):
    engine, belts = _go(monkeypatch, model_calls=[("confide", {"npcId": "npc:9"})], extraction='{"npcId":"npc:1"}')
    assert engine["calls"] == [("confide", "npc:9"), ("confide", "npc:1")]   # the model's refused call, then the belt's different one
    assert engine["told"] == ["npc:1"] and belts.count("auto-confide") == 1


def test_the_belt_never_presses_the_houseguest_the_engine_just_refused(monkeypatch):
    engine, belts = _go(monkeypatch, model_calls=[("confide", {"npcId": "npc:2"})], extraction='{"npcId":"npc:2"}', unknown=("npc:2",))
    assert engine["calls"] == [("confide", "npc:2")]   # only the model's call: the refused houseguest is not pressed again
    assert engine["told"] == [] and "auto-confide" not in belts


def test_a_model_confide_the_engine_took_with_nothing_disclosed_still_stands_the_belt_down(monkeypatch):
    engine, belts = _go(monkeypatch, model_calls=[("confide", {"npcId": "npc:1"})], extraction='{"npcId":"npc:2"}', silent=("npc:1",))
    assert engine["calls"] == [("confide", "npc:1")] and "auto-confide" not in belts   # {disclosed:false} is the engine's answer, not a refusal


def test_a_model_confide_that_disclosed_still_stands_the_belt_down(monkeypatch):
    engine, belts = _go(monkeypatch, model_calls=[("confide", {"npcId": "npc:1"})], extraction='{"npcId":"npc:2"}')
    assert engine["calls"] == [("confide", "npc:1")] and engine["told"] == ["npc:1"] and "auto-confide" not in belts


def test_a_belt_confide_the_engine_refuses_again_is_not_counted(monkeypatch):
    engine, belts = _go(monkeypatch, model_calls=[("confide", {"npcId": "npc:9"})], extraction='{"npcId":"npc:1"}', unknown=("npc:9", "npc:1"))
    assert engine["calls"] == [("confide", "npc:9"), ("confide", "npc:1")] and engine["told"] == []
    assert "auto-confide" not in belts   # success-gated: a null result is never a fired belt


def test_with_no_model_call_the_belt_still_fires_once(monkeypatch):
    engine, belts = _go(monkeypatch, model_calls=[], extraction='{"npcId":"npc:1"}')
    assert engine["calls"] == [("confide", "npc:1")] and belts.count("auto-confide") == 1


def test_a_malformed_model_confide_with_no_houseguest_id_leaves_the_belt_armed(monkeypatch):
    engine, belts = _go(monkeypatch, model_calls=[("confide", {})], extraction='{"npcId":"npc:1"}')
    assert engine["calls"] == [("confide", "npc:1")]   # the empty call recorded nothing; the belt recovers the press once
    assert engine["told"] == ["npc:1"] and belts.count("auto-confide") == 1


def test_a_planned_confide_that_landed_is_never_pressed_a_second_time_after_another_refusal(monkeypatch):
    import json
    from src import plan_commit as pc

    def loop_half(owner, session_id, tool_events, round_num, note_belt):
        tool_events.append({"round": round_num, "tool": "confide", "command": json.dumps({"npcId": "npc:1"}), "output": "", "exit_code": 0})
        return None

    monkeypatch.setattr(pc, "enabled", lambda: True)
    monkeypatch.setattr(pc, "loop_half", loop_half)
    engine, belts = _go(monkeypatch, model_calls=[("confide", {"npcId": "npc:9"})], extraction='{"npcId":"npc:1"}')
    assert engine["calls"] == [("confide", "npc:9")] and "auto-confide" not in belts   # the planned press already landed for npc:1


def test_the_extractor_is_given_the_full_roster_and_its_refused_answer_is_dropped_afterwards(monkeypatch):
    def next_one(prompt):  # wants npc:2; when npc:2 is not offered it picks the first houseguest listed instead
        return '{"npcId":"npc:2"}' if "npc:2 = " in prompt else '{"npcId":"npc:1"}'
    engine, belts = _go(monkeypatch, model_calls=[("confide", {"npcId": "npc:2"})], extraction=next_one, unknown=("npc:2",))
    assert engine["calls"] == [("confide", "npc:2")]   # npc:1 was never pressed in its place
    assert engine["told"] == [] and "auto-confide" not in belts
