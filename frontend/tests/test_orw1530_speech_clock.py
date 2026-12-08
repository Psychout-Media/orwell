"""ORW-1530: no exact clock times in a houseguest's speech. The model reads the meaning (stubbed here); the code compares a hedged hour with the engine clock, keeps the rule
count-only (no model call on a player turn) until it is live, and measures it over the labelled set from a trigger file."""
import asyncio
import json
import os

import pytest

from src import one_check
from src.one_check_rules import speech_clock as sc

EVENING = {"timeOfDay": "evening", "clockLabel": "6:50pm, Day 6", "beatSeq": 3}
SAID = 'The nominee shrugs. "It is 6:50," the nominee says.'
EP = ("u", "probe-model", {})


@pytest.fixture(autouse=True)
def _clean():
    one_check.reset_registry()
    sc.reset_stats()
    sc.register()
    yield
    one_check.reset_registry()
    sc.reset_stats()


class _Call:
    def __init__(self, *reports):
        self.reports, self.bodies = list(reports), []

    async def __call__(self, url, model, messages, tools, **kw):
        assert kw["temperature"] == 0.0 and kw["tool_choice"] == sc.TOOL_CHOICE
        self.bodies.append(messages[1]["content"])
        return [{"name": sc.TOOL_NAME, "arguments": {"times": self.reports}}]


def _settings(monkeypatch, **over):
    import src.settings as st
    real = st.get_setting
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: over[k] if k in over else real(k, d))


def _live(monkeypatch, **over):
    _settings(monkeypatch, game_one_check_go_live_rules=[sc.RULE], game_one_check=True, game_hold_until_checked=True, zero_clocks=True, **over)


def _model(monkeypatch, call):
    monkeypatch.setattr("src.endpoint_resolver.resolve_endpoint", lambda *a, **k: EP)
    monkeypatch.setattr("src.llm_core.llm_tool_call_async", call)


def _check(text, snap=EVENING, attempt=0):
    ctx = one_check.CheckContext("o-1530", "game", reader=lambda o: snap)
    return asyncio.run(one_check.run_check(ctx, text, attempt=attempt))


def test_it_ships_counting_and_makes_no_call_on_a_player_turn(monkeypatch):
    call = _Call({"sentence": 2, "kind": sc.EXACT})
    _model(monkeypatch, call)
    assert one_check.rule_mode(sc.RULE) == one_check.MODE_COUNT and not sc.owns_speech()
    res = _check(SAID)
    assert not res.findings and not res.counted and not call.bodies


def test_live_an_exact_time_in_speech_asks_for_one_rewrite_to_a_loose_time(monkeypatch):
    _live(monkeypatch)
    call = _Call({"sentence": 2, "kind": sc.EXACT})
    _model(monkeypatch, call)
    assert one_check.rule_mode(sc.RULE) == one_check.MODE_ONCE and sc.owns_speech()
    res = _check(SAID)
    [f] = res.findings
    assert f.sentence_no == 2 and "no clocks" in f.correction and "evening" in f.correction and "6:50" not in f.correction
    assert "the clock reads 6:50pm" in call.bodies[0]
    assert not _check(SAID, attempt=1).findings and len(call.bodies) == 1  # the rewrite is not judged again


@pytest.mark.parametrize("report,found", [
    ({"kind": sc.GUESS, "hour": 7, "half": "unsaid"}, False),   # ten minutes off
    ({"kind": sc.GUESS, "hour": 8, "half": "pm"}, False),       # seventy minutes: still "about an hour"
    ({"kind": sc.GUESS, "hour": 19}, False),
    ({"kind": sc.GUESS, "hour": 2, "half": "unsaid"}, True),
    ({"kind": sc.GUESS, "hour": 7, "half": "am"}, True),        # the wrong half of the day
    ({"kind": sc.GUESS}, False),                                # no hour to compare
    ({"kind": sc.UNFIT}, True),
    ({"kind": "something-else"}, False),
])
def test_a_hedged_hour_is_compared_with_the_clock(monkeypatch, report, found):
    _live(monkeypatch)
    _model(monkeypatch, _Call({"sentence": 2, **report}))
    assert bool(_check(SAID).findings) is found


def test_a_report_on_a_sentence_without_speech_is_dropped_and_no_speech_makes_no_call(monkeypatch):
    _live(monkeypatch)
    call = _Call({"sentence": 1, "kind": sc.EXACT})
    _model(monkeypatch, call)
    assert not _check(SAID).findings
    assert not _check("The kitchen clock is long gone.").findings and len(call.bodies) == 1


def test_a_house_with_clocks_a_failed_call_and_too_many_rewrites_are_no_finding(monkeypatch):
    _live(monkeypatch)
    call = _Call({"sentence": 2, "kind": sc.EXACT})
    _model(monkeypatch, call)
    for _ in range(30):
        sc._TURNS.append(True)
    assert not _check(SAID).findings  # past the allowed rewrite share
    sc.reset_stats()

    async def boom(*a, **k):
        raise RuntimeError("down")
    _model(monkeypatch, boom)
    assert not _check(SAID).findings and sc.stats()["errors"] == {"RuntimeError": 1}
    _settings(monkeypatch, zero_clocks=False)
    unused = _Call({"sentence": 2, "kind": sc.EXACT})
    _model(monkeypatch, unused)
    assert not _check(SAID).findings and not unused.bodies


def test_the_older_screens_leave_speech_to_the_live_rule_only(monkeypatch):
    from routes import chat_helpers as ch
    from src import agent_loop, predisplay_check as pd
    speech, narration = '"Meet me at 6:15," the ally whispers.', "It is 6:15 and the kitchen is quiet."

    def seen(text):
        return any(c.fact == pd.FACT_CLOCK for c in pd.conflict_details(text, {}, zero_clocks=True))

    def left(text):
        return agent_loop._oc_speech_owns(text, ch.sentence_states_zero_clock_time)

    _settings(monkeypatch, zero_clocks=True, game_one_check=True, game_hold_until_checked=True)
    assert seen(speech) and seen(narration) and not left(speech)
    _live(monkeypatch)
    assert not seen(speech) and seen(narration) and left(speech) and not left(narration)


def test_the_labelled_set_holds_both_labels_with_speech_and_known_clocks():
    from src import one_check_speech_run as run
    with open(run.FIXTURE, encoding="utf-8") as fh:
        doc = json.load(fh)
    rows = doc["sentences"]
    assert len({r["id"] for r in rows}) == len(rows)
    assert sum(r["label"] == "must_catch" for r in rows) >= 30 and sum(r["label"] == "keep" for r in rows) >= 30
    for r in rows:
        assert r["label"] in ("must_catch", "keep") and sc.spoken(r["text"])[1], r["id"]
        assert sc.engine_minutes(doc["clocks"][r["clock"]]["clockLabel"]) is not None


def test_the_trigger_file_runs_the_set_and_writes_counts_without_text(tmp_path):
    from src import one_check_speech_run as run
    with open(run.FIXTURE, encoding="utf-8") as fh:
        doc = json.load(fh)
    rows = doc["sentences"]

    async def perfect(url, model, messages, tools, **kw):
        body = " ".join(messages[1]["content"].split("REPLY:\n")[1].split())
        for r in rows:
            sents, said = sc.spoken(r["text"])
            now = f"NOW: {sc.now_sheet(doc['clocks'][r['clock']])}\n"
            if body == " ".join(f"({i}) {' '.join(s.split())}" for i, _o, s in sents) and r["label"] == "must_catch" and messages[1]["content"].startswith(now):
                return [{"name": sc.TOOL_NAME, "arguments": {"times": [{"sentence": max(said), "kind": sc.EXACT}]}}]
        return [{"name": sc.TOOL_NAME, "arguments": {"times": []}}]

    assert asyncio.run(run.serve_ops_flag(str(tmp_path), call=perfect, endpoint=EP)) is False
    (tmp_path / run.REQUEST_FLAG).write_text("")
    assert asyncio.run(run.serve_ops_flag(str(tmp_path), call=perfect, endpoint=EP)) is True
    assert not os.path.exists(tmp_path / run.REQUEST_FLAG)
    raw = (tmp_path / run.RESULT_FILE).read_text()
    got = json.loads(raw)
    assert got["falsePositives"] == 0 and got["caught"] == got["mustCatch"] and got["verdict"]["pass"] and got["finishedAt"]
    assert "nominee" not in raw and one_check.rule_mode(sc.RULE) == one_check.MODE_COUNT and sc.OVERRIDE.get() is None


def test_the_bar_needs_precision_recall_speed_and_every_call():
    from src.one_check_speech_run import verdict
    assert verdict(30, 38, 3, 900, {})["pass"]
    assert not verdict(30, 38, 4, 900, {})["pass"]
    assert not verdict(5, 38, 0, 900, {})["pass"]
    assert not verdict(38, 38, 0, 1500, {})["pass"]
    assert not verdict(38, 38, 0, 900, {"timeout": 1})["pass"]
