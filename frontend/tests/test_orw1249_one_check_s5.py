"""ORW-1249 S5 (TC-4.1 outcome family, TC-4.3): a closed-set outcome claim and a wrong nominee are judged by the one check against the engine's board, never by their words alone; both rules
enter in COUNT mode, and only a rule promoted to a finding makes the pre-emission guard leave its sentence to the check (the chyron rail stops with it). Stubbed engine, invented names."""
import asyncio

import pytest

from test_one_check_scene import EARLY, EVICTED, VOTED_OUT, _sig, _state

pytestmark = [pytest.mark.usefixtures("zero_clocks_off")]
OWNER = "o-s5"


@pytest.fixture(autouse=True)
def _clean():
    from routes import chat_helpers as ch
    from src import one_check
    one_check.reset_registry()
    yield
    one_check.reset_registry()
    ch._LAST_BEAT_SIG.pop(ch._desync_key(OWNER), None)


def _check(text, state, before, modes=None):
    from routes import chat_helpers as ch
    from src import one_check
    from src.one_check_rules import outcome
    outcome.register()
    for k, v in (modes or {}).items():
        one_check.RULE_MODES[k] = v
    ch._LAST_BEAT_SIG[ch._desync_key(OWNER)] = before
    ctx = one_check.CheckContext(OWNER, "game", reader=lambda o: state)
    res = asyncio.run(one_check.run_check(ctx, text))
    return res, ctx


def test_both_rules_are_registered_in_count_mode_by_default():
    from src import one_check
    from src.one_check_rules import outcome, register_all
    register_all()
    assert set(outcome.RULES) <= set(one_check.registered_rules())
    assert all(one_check.rule_mode(r) == one_check.MODE_COUNT for r in outcome.RULES)
    assert not any(outcome.defers_to_check(r) for r in outcome.RULES)


def test_a_vote_result_the_board_does_not_back_is_counted_and_never_a_finding_in_count_mode():
    res, ctx = _check(VOTED_OUT, _state(), _sig())
    assert [c.rule for c in res.counted] == ["outcome-claim"] and not res.findings
    assert ctx.reads == 1  # the board came from the check's one snapshot: no second read


def test_promoted_it_is_a_finding_with_the_outcome_correction():
    from src import one_check
    res, _ = _check(VOTED_OUT, _state(), _sig(), modes={"outcome-claim": one_check.MODE_FINDING})
    assert [f.rule for f in res.findings] == ["outcome-claim"] and res.findings[0].fact_kind == "outcome"
    assert res.findings[0].sentence == VOTED_OUT


def test_the_same_words_after_the_engine_evicted_her_are_not_a_hit():
    from src import one_check
    res, _ = _check(VOTED_OUT, _state(evict_ana=True), _sig(**EVICTED), modes={"outcome-claim": one_check.MODE_FINDING})
    assert not res.findings and not [c for c in res.counted if c.rule == "outcome-claim"]


def test_no_starting_signature_no_hit():
    from routes import chat_helpers as ch
    from src import one_check
    from src.one_check_rules import outcome
    outcome.register()
    ch._LAST_BEAT_SIG.pop(ch._desync_key(OWNER), None)
    res = asyncio.run(one_check.run_check(one_check.CheckContext(OWNER, "game", reader=lambda o: _state()), EARLY))
    assert not [c for c in res.counted + res.findings if c.rule in outcome.RULES]


def test_a_houseguest_staged_on_the_block_who_is_not_a_nominee_is_counted():
    before = _sig(phase="nominations", nomNames=["Bo Lane", "Cy Moss"], noms=["b", "c"])
    res, _ = _check("Ana Reed is on the block this week.", _state(phase="nominations"), before)
    assert "nominee-status" in [c.rule for c in res.counted]
    res2, _ = _check("Bo Lane is on the block this week.", _state(phase="nominations"), before)
    assert "nominee-status" not in [c.rule for c in res2.counted]


# ---- the guard: it defers only to a promoted rule, and only when the check is judging ------------------------------------------------------------------------------------------------

def _guard(text, oc_defer, promote):
    from routes import chat_helpers as ch
    from src import agent_loop, one_check
    from src.one_check_rules import outcome
    outcome.register()
    if promote:
        one_check.RULE_MODES["outcome-claim"] = one_check.MODE_FINDING
    ch._LAST_BEAT_SIG[ch._desync_key(OWNER)] = _sig()
    kw = {"oc_defer": True} if oc_defer else {}
    return asyncio.run(agent_loop._pre_emission_outcome_guard(text, OWNER, **kw))


@pytest.mark.parametrize("oc_defer,promote,kept", [(False, False, False), (True, False, False), (False, True, False), (True, True, True)])
def test_the_outcome_cut_stops_only_when_the_check_judges_a_promoted_outcome_rule(monkeypatch, oc_defer, promote, kept):
    from routes import chat_helpers as ch
    assert ch._sentence_has_chyron_covered_claim(EARLY)

    async def board_contradicts(user, sentence):  # ORW-1303: the engine's answer is 'yes, contradiction'; the pattern alone never cuts
        return False
    monkeypatch.setattr(ch, "screen_streamed_outcome", board_contradicts)
    out = _guard(EARLY, oc_defer, promote)
    assert (EARLY in out) is kept


def test_the_guard_call_sites_pass_the_defer_only_from_the_check():
    from pathlib import Path
    src = Path(__file__).resolve().parents[1].joinpath("src", "agent_loop.py").read_text()
    assert '_pre_emission_outcome_guard(counted, owner, **({"oc_defer": True} if (oc_report or _OC_REWRITE_PASS.get()) else {}))' in src
    assert "_OC_REWRITE_PASS.set(True)" in src and "_OC_REWRITE_PASS.reset(_oc_tok)" in src
