"""ORW-1249 C.2 (the Coordinator 2026-12-04): with the fact judge on, the C.2 verdict scores only the rules that would act at go-live (setting
`game_one_check_go_live_rules`, default fact-judge, scene-breaker and, since ORW-1253, player-voice); every other rule is reported beside the score. `role-claim` is
count-only while the judge is on: the judge owns role and outcome claims. Fixtures are the labelled tuning set (set 1); ids only."""
import asyncio
import importlib.util
from pathlib import Path

import pytest

from src import one_check
from src.one_check_rules import register_all

FE = Path(__file__).resolve().parents[1]
SET1 = FE / "tests" / "support_orw1382_held_out.json"


def _harness():
    spec = importlib.util.spec_from_file_location("_c2_measure_t", FE / "scripts" / "orw1249_c2_measure.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def _clean():
    one_check.reset_registry()
    register_all()
    yield
    one_check.reset_registry()


def _settings(monkeypatch, **kv):
    import src.settings as st
    real = st.get_setting
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: kv[k] if k in kv else real(k, d))


def test_the_go_live_set_is_a_named_setting_with_the_judge_the_scene_breaker_and_the_turn_rules_by_default(monkeypatch):
    assert one_check.go_live_rules() == ("fact-judge", "scene-breaker", "player-voice", "knowledge-wall", "invented-confession", "tell-faithfulness", "presence-wall", "knowledge-paraphrase", "predisplay-bed-claim", "predisplay-room-claim")  # ORW-1299: the unbacked bed and room claims are live; ORW-1531: narration-time back to count-only; ORW-1253: player-voice; ORW-1304: the secret rules
    _settings(monkeypatch, game_one_check_go_live_rules=["scene-breaker"])
    assert one_check.go_live_rules() == ("scene-breaker",)


def test_role_claim_is_count_only_while_the_judge_is_on_whatever_the_table_says(monkeypatch):
    one_check.RULE_MODES["role-claim"] = one_check.MODE_FINDING
    _settings(monkeypatch, game_one_check_judge=True)
    assert one_check.rule_mode("role-claim") == one_check.MODE_COUNT
    assert one_check.rule_mode("scene-breaker") == one_check.MODE_FINDING  # a go-live rule acts
    _settings(monkeypatch, game_one_check_judge=True, game_one_check_go_live_rules=["role-claim"])
    assert one_check.rule_mode("role-claim") == one_check.MODE_COUNT  # never promoted while the judge is on
    assert one_check.rule_mode("scene-breaker") == one_check.MODE_COUNT
    _settings(monkeypatch, game_one_check_judge=False)
    assert one_check.rule_mode("role-claim") == one_check.MODE_FINDING


def test_scored_rules_decide_the_counts_and_the_rest_are_reported_beside():
    h = _harness()
    every = asyncio.run(h.measure_async(SET1, "none"))
    scored = asyncio.run(h.measure_async(SET1, "none", score=("scene-breaker",)))
    assert "role-claim" in every["by_rule"] and every["false_positives"] >= 1  # without a score, every rule counts (unchanged)
    assert scored["by_rule"] == every["by_rule"] and scored["scored_rules"] == ["scene-breaker"]
    assert "role-claim" in scored["counted_beside"] and "scene-breaker" not in scored["counted_beside"]
    assert scored["false_positives"] == 0 and scored["flagged_keep_ids"] == []
    assert scored["caught"] == scored["by_rule"].get("scene-breaker", {}).get("catch", 0) <= every["caught"]


def test_the_verdict_run_scores_the_go_live_set():
    src = (FE / "src" / "one_check_judge_run.py").read_text(encoding="utf-8")
    assert "h.measure_async(p, baseline, score=go_live)" in src and '"goLiveRules": list(go_live)' in src


def test_the_rewrite_rate_limit_never_holds_back_a_measured_row(monkeypatch):
    """ORW-1249: once the judge acts, more than 5 percent flagged turns suppresses it; a labelled set must be measured in full."""
    from src.one_check_rules import fact_judge as fj

    async def judge(text, sheet, **kw):
        return [(1, 0, text, "hoh")]
    monkeypatch.setattr(fj, "judge", judge)
    fj.reset_stats()
    h = _harness()
    out = asyncio.run(h.measure_async(SET1, "none", score=(fj.RULE,)))
    assert out["caught"] == out["must_catch"] and out["false_positives"] == out["keep"]
    assert fj.stats()["turnsJudged"] == 0 and fj.stats()["suppressedByRate"] == 0
    fj.reset_stats()
