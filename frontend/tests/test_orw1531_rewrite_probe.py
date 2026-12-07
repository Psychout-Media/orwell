"""ORW-1531: the ops-file probe that runs real-narrator turns through the one check, here with stubbed models: counts and latencies only, no game touched."""
import asyncio
import json
import re

import src.agent_tools  # noqa: F401  (import order: agent_tools before routes.chat_helpers)
import src.llm_core as lc
from src import one_check_rewrite_probe as probe
from src.one_check_rules import fact_judge as fj

NARRATOR = ("http://narrator.invalid/v1", "probe-narrator", {"Authorization": "Bearer not-a-real-key"})
UTILITY = ("http://judge.invalid/v1", "probe-utility", {})
DRAFT = "You settle onto the couch while Delta stirs a mug and Echo shrugs."
FIXED = "You settle onto the couch. Delta stirs a mug and says nothing about the week."
WRONG = re.compile("|".join(re.escape(s) for s in probe.WRONG_SENTENCES))


async def _judge(url, model, messages, tools, **kw):
    lines = re.findall(r"^\((\d+)\) (.*)$", messages[-1]["content"], re.M)
    return [{"name": fj.TOOL_NAME, "arguments": {"contradictions": [{"sentence": int(n), "key": "hoh"} for n, line in lines if WRONG.search(line)]}}]


def _models(monkeypatch, rewritten=FIXED, draft=DRAFT):
    from src import orwell_engine

    async def no_engine(*a, **kw):
        raise AssertionError("the probe must not touch a game")
    for name in ("get_game_state", "get_game_state_polled"):
        monkeypatch.setattr(orwell_engine, name, no_engine)
    sent: list = []

    async def rewrite(**kw):
        sent.append(kw["messages"])
        if isinstance(rewritten, Exception):
            raise rewritten
        return rewritten
    monkeypatch.setattr(lc, "llm_call_async", rewrite)

    async def first(**kw):
        return draft
    return {"narrator": NARRATOR, "utility": UTILITY, "draft_call": first, "judge_call": _judge}, sent


def test_planted_turns_are_rewritten_and_counted(monkeypatch):
    fj.reset_stats()
    kw, sent = _models(monkeypatch)
    out = asyncio.run(probe.run(8, **kw))
    assert out["planted"] == {"turns": 4, "flagged": 4, "rewrites": 4, "rewritePass": 4, "rewriteFail": 0, "plainLines": 0, "pauseLines": 0}
    assert out["asWritten"]["turns"] == 4 and out["asWritten"]["rewrites"] == 0 and out["total"]["turns"] == 8
    assert out["foundByRule"]["fact-judge"] == 4 and out["errors"] == {} and out["judge"]["calls"] >= 8
    assert len(sent) == 4 and out["latencyMs"]["rewrite"]["p95"] is not None
    # the rewrite window of live turns is untouched, and the judge is not held back by it
    assert fj.stats()["turnsJudged"] == 0 and fj.stats()["suppressedByRate"] == 0
    assert fj.OVERRIDE.get() is None and fj.UNMETERED.get() is False


def test_the_result_holds_no_text_key_or_address(monkeypatch):
    kw, _ = _models(monkeypatch)
    blob = json.dumps(asyncio.run(probe.run(4, **kw)))
    for secret in (DRAFT, FIXED, "settles", "couch", "not-a-real-key", "invalid", "Head of Household", "nominees on the block"):
        assert secret not in blob


def test_a_rewrite_that_is_still_wrong_or_fails_is_a_fail_with_the_plain_line(monkeypatch):
    kw, _ = _models(monkeypatch, rewritten=DRAFT + " " + probe.WRONG_SENTENCES[0])
    out = asyncio.run(probe.run(2, **kw))
    assert (out["planted"]["rewriteFail"], out["planted"]["plainLines"], out["planted"]["pauseLines"]) == (1, 1, 0)
    kw, _ = _models(monkeypatch, rewritten=TimeoutError())
    out = asyncio.run(probe.run(2, **kw))
    assert out["planted"]["rewriteFail"] == 1 and out["errors"] == {"rewrite:TimeoutError": 1}


def test_a_failed_draft_is_counted_by_class_and_the_run_goes_on(monkeypatch):
    kw, _ = _models(monkeypatch)
    calls = []

    async def draft(**k):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the message of an error is never written")
        return DRAFT
    out = asyncio.run(probe.run(3, **{**kw, "draft_call": draft}))
    assert out["errors"] == {"draft:RuntimeError": 1} and out["total"]["turns"] == 2


def test_the_flag_runs_once_and_writes_the_result(monkeypatch, tmp_path):
    kw, _ = _models(monkeypatch)
    assert asyncio.run(probe.serve_ops_flag(str(tmp_path), **kw)) is False
    (tmp_path / probe.REQUEST_FLAG).write_text("4\n", encoding="utf-8")
    assert asyncio.run(probe.serve_ops_flag(str(tmp_path), **kw)) is True
    assert not (tmp_path / probe.REQUEST_FLAG).exists()
    got = json.loads((tmp_path / probe.RESULT_FILE).read_text(encoding="utf-8"))
    assert got["requested"] == 4 and got["total"]["turns"] == 4 and got["finishedAt"]
    assert asyncio.run(probe.serve_ops_flag(str(tmp_path), **kw)) is False


def test_the_turn_count_is_bounded():
    assert [probe.clamp_turns(x) for x in ("", "abc", "0", "7", "5000")] == [probe.DEFAULT_TURNS, probe.DEFAULT_TURNS, 1, 7, probe.MAX_TURNS]


def test_the_app_starts_the_watcher():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
    assert "one_check_rewrite_probe.watch_ops_flag()" in src
