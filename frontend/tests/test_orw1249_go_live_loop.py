"""ORW-1249 go-live: the game turn on the SHIPPED settings. The fact judge and the scene breaker act (one rewrite of the whole held reply); the rules that are still count-only leave their streaming
screens working as before. Stubbed narrator, judge and engine; invented names."""
import pytest

import src.agent_tools  # noqa: F401  (import order: agent_tools before routes.chat_helpers)
from test_one_check_wired import BOARD, _clean, _run, _rw  # noqa: F401  (the registry reset fixture rides along)
from test_orw408_sentence_rewrite import CLEAN_A, TAIL
from test_orw1235_whole_reply import _PHANTOM, _REDO

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off")]

WRONG = "Ana Reed still wears the crown from the last contest. "
FIXED = "Ana Reed tops up the kettle and says nothing about the week."


def _judge(monkeypatch, flags=("wears the crown",)):
    """The utility model: reports every numbered sentence that holds one of `flags`."""
    import re
    import src.llm_core as lc
    from src.one_check_rules import fact_judge as fj
    sent: list = []

    async def call(url, model, messages, tools, **kw):
        sent.append(messages[-1]["content"])
        lines = re.findall(r"^\((\d+)\) (.*)$", messages[-1]["content"], re.M)
        return [{"name": fj.TOOL_NAME, "arguments": {"contradictions": [{"sentence": int(n), "key": "hoh"} for n, line in lines if any(f in line for f in flags)]}}]
    monkeypatch.setattr(fj, "_endpoint", lambda owner: ("http://judge.invalid/v1", "probe-utility", {}))
    monkeypatch.setattr(lc, "llm_tool_call_async", call)
    fj.reset_stats()
    return sent


def test_a_wrong_fact_the_judge_reports_is_rewritten_before_the_player_sees_it(monkeypatch, caplog):
    import logging
    caplog.set_level(logging.INFO)
    sent = _judge(monkeypatch)
    calls = _rw(monkeypatch, FIXED)
    shown, stored, _ = _run(monkeypatch, [{"deltas": [CLEAN_A, WRONG, TAIL]}], owner="golive-judge")
    assert shown.strip() == FIXED and len(calls) == 1 and sent
    line = [r.getMessage() for r in caplog.records if r.getMessage().startswith("[one-check] findings")]
    assert len(line) == 1 and "rules=fact-judge" in line[0] and "result=rewritten" in line[0]


def test_a_rewrite_that_is_still_wrong_gives_the_plain_line(monkeypatch):
    _judge(monkeypatch)
    _rw(monkeypatch, WRONG + FIXED)
    shown, _, _ = _run(monkeypatch, [{"deltas": [CLEAN_A, WRONG, TAIL]}], owner="golive-plain")
    assert "crown" not in shown and "here with you right now" in shown


def test_with_no_utility_model_the_reply_is_shown_as_written(monkeypatch):
    calls = _rw(monkeypatch, "never used")
    shown, _, _ = _run(monkeypatch, [{"deltas": [CLEAN_A, TAIL]}], owner="golive-open")
    assert shown.strip() == (CLEAN_A + TAIL).strip() and calls == []


def test_the_presence_wall_is_a_live_rule_so_the_check_writes_a_phantom_reply_again(monkeypatch, caplog):
    """ORW-1288: the presence wall is on the go-live list; the check, not the streaming screen, handles an absent houseguest put in the room."""
    import logging
    caplog.set_level(logging.INFO)
    sent = _judge(monkeypatch)
    calls = _rw(monkeypatch, _REDO)
    shown, _, _ = _run(monkeypatch, [{"deltas": [CLEAN_A, _PHANTOM, TAIL]}], owner="golive-wall", redo="never used")
    assert shown.strip() == _REDO and len(calls) == 1, "one rewrite of the whole reply"
    assert sent and "never gone" not in sent[-1] and "tops up the kettle" in sent[-1], "the last read the judge made is the rewrite, not the discarded draft"
    line = [r.getMessage() for r in caplog.records if r.getMessage().startswith("[one-check] findings")]
    assert len(line) == 1 and "result=rewritten" in line[0] and "presence-wall" in line[0]


def test_a_rewrite_that_still_stages_the_absent_houseguest_becomes_the_plain_line(monkeypatch):
    _judge(monkeypatch)
    _rw(monkeypatch, FIXED + " " + _PHANTOM.strip())
    shown, _, _ = _run(monkeypatch, [{"deltas": [CLEAN_A, WRONG, TAIL]}], owner="golive-rewrite-wall")
    assert "never gone" not in shown and "here with you right now" in shown
