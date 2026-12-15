"""ORW-1309 (TC-4.9): the faithfulness judge runs in shadow on a non-production deployment, its slips the one check did not also find are counted for the season report, and the persona
family (a houseguest out of voice) is a rule of the one check. Models are stubbed; roles only."""
from __future__ import annotations

import asyncio

import pytest

from src import judge_shadow, one_check, one_check_turn, orwell_accuracy_report as rep, orwell_sync_ledger as led
from src.faithfulness import faithfulness_mode
from src.one_check_rules import fact_judge, persona_judge, canon_judge

@pytest.fixture(autouse=True)
def _ledger_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(led, "LEDGER_PATH", tmp_path / "orwell_sync_ledger.json")
    led._PENDING_COUNTERS.clear()
    for k in ("ORWELL_DEPLOYMENT", "ORWELL_FAITHFULNESS_MODE"):
        monkeypatch.delenv(k, raising=False)


QUIET, LOUD = "Role-Quiet", "Role-Loud"
STATE = {"phase": "week", "week": 1, "beatSeq": 3, "ceremony": {}, "whereabouts": {"room": "kitchen", "present": [{"id": "npc:1", "name": QUIET}]},
         "house": [{"id": "npc:1", "name": QUIET, "status": "active", "archetype": "floater", "demeanor": "hushed and watchful", "strategyStyle": "lies low", "hiddenElements": ["SEALED-SECRET"]},
                   {"id": "npc:2", "name": LOUD, "status": "active", "archetype": "showboat", "demeanor": "loud and cheerful"}]}


def test_the_judge_default_is_shadow_off_production_and_active_in_production(monkeypatch):
    monkeypatch.delenv("ORWELL_FAITHFULNESS_MODE", raising=False)
    monkeypatch.delenv("ORWELL_DEPLOYMENT", raising=False)
    assert faithfulness_mode() == "active"  # unset = production
    monkeypatch.setenv("ORWELL_DEPLOYMENT", "dev")
    assert faithfulness_mode() == "shadow"
    monkeypatch.setenv("ORWELL_FAITHFULNESS_MODE", "off")  # an explicit value still wins
    assert faithfulness_mode() == "off"


def test_a_shadow_slip_is_counted_and_counted_uncaught_when_the_one_check_found_nothing_of_its_family(monkeypatch):
    one_check.reset_registry()
    from src.one_check_rules import register_all
    register_all()
    led._PENDING_COUNTERS.clear()
    judge_shadow.note_slip("u1", "board")
    c = led.peek_counters("u1")
    assert c == {"judge-slip:board": 1, "judge-uncaught:board": 1}
    led.note_counter("u2", "one-check-found:outcome-claim" if one_check.rule_kind("outcome-claim") else "one-check-found:" + next(r for r in one_check.registered_rules() if one_check.rule_kind(r) == "outcome"))
    judge_shadow.note_slip("u2", "board")
    assert led.peek_counters("u2").get("judge-uncaught:board") is None and led.peek_counters("u2")["judge-slip:board"] == 1
    led.note_counter("u3", "one-check-counted:" + persona_judge.RULE)
    judge_shadow.note_slip("u3", "persona")
    assert "judge-uncaught:persona" not in led.peek_counters("u3")  # a counted finding is a catch too
    led._PENDING_COUNTERS.clear()


def test_the_season_report_counts_uncaught_judge_slips_and_the_gate_reads_zero():
    led._PENDING_COUNTERS.clear()
    u = "u-report"
    led.note_counter(u, "judge-slip:persona", 2)
    led.note_counter(u, "judge-uncaught:persona")
    led.note_counter(u, "judge-slip:board")
    led.record_turn(u, session="s1")
    r = led.accuracy_report(u)
    assert r["judgeUncaught"] == {"persona": 1} and r["judgeSlips"] == {"board": 1, "persona": 2}
    assert "judge slips (not found by the one check): board 1 (0); persona 2 (1)" in rep.format_line(u, "s1", r)
    assert any("faithfulness judge (shadow) reported persona on 1 turns" in m for m in rep.missed_targets(r))


@pytest.fixture
def world(monkeypatch):
    one_check.reset_registry()
    canon_judge.reset()
    w = {"answer": {}, "calls": []}

    async def state(owner):
        return STATE

    async def call(url, model, messages, tools, **kw):
        body = messages[1]["content"]
        w["calls"].append(body)
        cards, reply = body.split("REPLY:\n")
        num = lambda block, words: next((int(ln[1:ln.index(")")]) for ln in block.splitlines() if ln.startswith("(") and words in ln), None)
        found = [{"sentence": num(reply, s), "card": num(cards, c), "why": "JUDGE-WORDS"} for s, c in w["answer"].items()]
        return [{"name": persona_judge.TOOL_NAME, "arguments": {"outOfVoice": [x for x in found if x["sentence"] and x["card"]]}}]

    monkeypatch.setattr(one_check, "_default_reader", state)
    monkeypatch.setattr("src.llm_core.llm_tool_call_async", call)
    monkeypatch.setattr("src.endpoint_resolver.resolve_endpoint", lambda *a, **k: ("http://x", "m", {}))
    monkeypatch.setattr(fact_judge, "enabled", lambda: False)
    monkeypatch.setattr(canon_judge, "enabled", lambda: False)
    monkeypatch.setattr(persona_judge, "enabled", lambda: True)
    yield w
    one_check.reset_registry()


def run(draft, rewritten=""):
    notes = []

    async def rewrite(messages):
        notes.append(messages[-1]["content"])
        return rewritten

    return asyncio.run(one_check_turn.check_turn("owner", draft, messages=[{"role": "user", "content": "I listen."}], rewrite=rewrite)), notes


def test_a_houseguest_out_of_voice_is_a_finding_corrected_with_their_own_public_card(world):
    world["answer"] = {"bellows": QUIET}
    v, notes = run(f"{QUIET} stands on the table and bellows a speech to the whole house.", rewritten=f"{QUIET} murmurs a few words, watching the room.")
    assert v.result == "rewritten" and v.rules == (persona_judge.RULE,)
    assert "hushed and watchful" in notes[0] and "JUDGE-WORDS" not in notes[0]  # the card line, never the judge's words
    assert "SEALED-SECRET" not in world["calls"][0] and "hiddenElements" not in world["calls"][0]  # only the public card is shown


def test_a_houseguest_in_voice_passes_and_a_failed_rewrite_never_becomes_the_plain_line(world):
    v, notes = run(f"{QUIET} murmurs a word and watches the room.")
    assert v.result == "pass" and not notes
    world["answer"] = {"bellows": QUIET}
    v, notes = run(f"{QUIET} bellows a speech.", rewritten="")
    assert v.result == "pass" and v.text is None  # once-mode: the reply stands when the rewrite fails


def test_the_persona_family_follows_the_deployment_and_an_explicit_setting_wins(monkeypatch):
    monkeypatch.undo()
    monkeypatch.delenv("ORWELL_DEPLOYMENT", raising=False)
    from src import settings as s
    monkeypatch.setattr(s, "get_setting", lambda k, d=None: d)
    assert persona_judge.enabled() is False  # production: the active judge covers persona
    monkeypatch.setenv("ORWELL_DEPLOYMENT", "dev")
    assert persona_judge.enabled() is True
    monkeypatch.setattr(s, "get_setting", lambda k, d=None: False if k == "game_one_check_persona_judge" else d)
    assert persona_judge.enabled() is False
