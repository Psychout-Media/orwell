"""ORW-1238 — the overseer's lever comes from the rule table, never from a sampled model reply.

Roles only, no names. A stub model that always answers with a lever different from the rule table
must never change the dispatched lever; with the explain setting off the model is not called at all.
"""
import asyncio
import json

from src import overseer


def _sig(**kw):
    base = dict(in_advance_phase=True, play_quiet=False, engaged_scene=True,
                recorded_interaction=False, progression_tool_called=False,
                desync=True, io_error=False)
    base.update(kw)
    return overseer.Signals(**base)


class _StubModel:
    def __init__(self, lever):
        self.lever = lever
        self.calls = 0

    def __call__(self, prompt):
        self.calls += 1
        return json.dumps({"level": "action", "kind": "x",
                           "diagnosis": "model says so", "lever": self.lever})


def _decide(sig, model):
    return asyncio.run(overseer.decide_verdict(sig, model))


def test_rule_table_lever_wins_over_a_different_model_lever(monkeypatch):
    monkeypatch.setenv("ORWELL_OVERSEER_EXPLAIN", "1")
    sig = _sig()
    expected = overseer._heuristic_verdict(sig).lever
    model = _StubModel("force-advance")
    assert model.lever != expected
    verdict = _decide(sig, model)
    assert model.calls == 1  # explanation requested, but it never picks the lever
    assert verdict.lever == expected
    assert overseer.dispatch_lever(verdict, {expected: lambda: True})["lever"] == expected


def test_same_telemetry_same_lever_20_times(monkeypatch):
    monkeypatch.delenv("ORWELL_OVERSEER_EXPLAIN", raising=False)
    levers = {_decide(_sig(), _StubModel(l)).lever
              for l in overseer.LEVERS for _ in range(4)} 
    assert len(levers) == 1


def test_explain_off_makes_no_model_call(monkeypatch):
    monkeypatch.delenv("ORWELL_OVERSEER_EXPLAIN", raising=False)
    assert overseer.overseer_explain_enabled() is False
    model = _StubModel("hold")
    verdict = _decide(_sig(), model)
    assert model.calls == 0
    assert verdict.lever == overseer._heuristic_verdict(_sig()).lever


def test_failing_model_never_changes_the_lever(monkeypatch):
    monkeypatch.setenv("ORWELL_OVERSEER_EXPLAIN", "1")
    def boom(prompt):
        raise RuntimeError("down")
    assert _decide(_sig(), boom).lever == overseer._heuristic_verdict(_sig()).lever


def test_no_symptom_means_no_verdict(monkeypatch):
    sig = overseer.Signals()
    assert _decide(sig, _StubModel("escalate")) is None
