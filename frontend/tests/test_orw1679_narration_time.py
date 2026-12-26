"""ORW-1679: the narrator placing the present in the wrong part of the day (`narration-time`, the narration sibling of `speech-clock`). The model reads the meaning (stubbed here);
the rule counts only (no model call on a player turn) until it is live, and is measured from the same trigger file as `speech-clock`, set `narration`."""
import asyncio
import json
import os

import pytest

from src import one_check
from src.one_check_rules import narration_time as nt
from src.one_check_rules import speech_clock as sc

EVENING = {"timeOfDay": "evening", "clockLabel": "6:50pm, Day 6", "beatSeq": 3}
TEXT = 'The nominee shrugs. Pale morning light lies along the deck. "What a morning," the nominee says.'
EP = ("u", "probe-model", {})


@pytest.fixture(autouse=True)
def _clean():
    one_check.reset_registry()
    sc.reset_stats()
    nt.reset_stats()
    nt.register()
    yield
    one_check.reset_registry()
    sc.reset_stats()
    nt.reset_stats()


class _Call:
    def __init__(self, *sentences):
        self.sentences, self.bodies = list(sentences), []

    async def __call__(self, url, model, messages, tools, **kw):
        assert kw["temperature"] == 0.0 and kw["tool_choice"] == nt.TOOL_CHOICE
        self.bodies.append(messages[1]["content"])
        return [{"name": nt.TOOL_NAME, "arguments": {"sentences": [{"sentence": n} for n in self.sentences]}}]


def _settings(monkeypatch, **over):
    import src.settings as st
    real = st.get_setting
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: over[k] if k in over else real(k, d))


def _model(monkeypatch, call):
    monkeypatch.setattr("src.endpoint_resolver.resolve_endpoint", lambda *a, **k: EP)
    monkeypatch.setattr("src.llm_core.llm_tool_call_async", call)


def _check(text, snap=EVENING, attempt=0):
    ctx = one_check.CheckContext("o-1679", "game", reader=lambda o: snap)
    return asyncio.run(one_check.run_check(ctx, text, attempt=attempt))


def test_out_of_the_go_live_list_it_only_counts_and_makes_no_call_on_a_player_turn(monkeypatch):
    _settings(monkeypatch, game_one_check_go_live_rules=[])  # the rollback
    call = _Call(2)
    _model(monkeypatch, call)
    assert one_check.rule_mode(nt.RULE) == one_check.MODE_COUNT
    res = _check(TEXT)
    assert not res.findings and not call.bodies


def test_live_a_wrong_light_in_the_narration_asks_for_one_rewrite_and_only_the_narrators_words_are_sent(monkeypatch):
    _settings(monkeypatch, game_one_check_go_live_rules=[nt.RULE], game_one_check=True)
    call = _Call(2)
    _model(monkeypatch, call)
    assert one_check.rule_mode(nt.RULE) == one_check.MODE_ONCE
    res = _check(TEXT)
    [f] = res.findings
    assert f.sentence_no == 2 and "evening" in f.correction
    sent = call.bodies[0]
    assert "the clock reads 6:50pm" in sent and "Pale morning light" in sent and "What a morning" not in sent  # the words inside quotation marks never reach the judge
    assert not _check(TEXT, attempt=1).findings and len(call.bodies) == 1  # the rewrite is not judged again


def test_a_report_on_a_sentence_that_is_all_quoted_speech_is_dropped_and_a_failed_call_is_no_finding(monkeypatch):
    _settings(monkeypatch, game_one_check_go_live_rules=[nt.RULE], game_one_check=True)
    only_said = 'The nominee shrugs. "What a morning, everyone."'
    _model(monkeypatch, _Call(2))  # the second sentence is only a quotation
    assert not _check(only_said).findings

    async def broken(*a, **k):
        raise RuntimeError("down")
    _model(monkeypatch, broken)
    assert not _check(TEXT).findings


def test_the_labelled_narration_rows_hold_both_labels_and_known_clocks():
    from src import one_check_speech_run as run
    with open(run.FIXTURE, encoding="utf-8") as fh:
        doc = json.load(fh)
    rows = doc["narration"]
    assert len({r["id"] for r in rows}) == len(rows)
    assert sum(r["label"] == "must_catch" for r in rows) >= 15 and sum(r["label"] == "keep" for r in rows) >= 20
    for r in rows:
        assert r["label"] in ("must_catch", "keep") and r["clock"] in doc["clocks"], r["id"]


def test_the_trigger_file_runs_the_narration_set_only_when_it_names_it(tmp_path, monkeypatch):
    _settings(monkeypatch, game_one_check_go_live_rules=[])  # the measurement leaves the mode alone: out of the list it stays counting
    from src import one_check_speech_run as run
    with open(run.FIXTURE, encoding="utf-8") as fh:
        doc = json.load(fh)
    rows = doc["narration"]

    async def perfect(url, model, messages, tools, **kw):
        if tools[0]["function"]["name"] != nt.TOOL_NAME:
            return [{"name": sc.TOOL_NAME, "arguments": {"times": []}}]
        for r in rows:
            sents, bare = nt._outside_quotes_sentences(r["text"])
            now = f"NOW: {sc.now_sheet(doc['clocks'][r['clock']])}\n"
            if r["label"] == "must_catch" and messages[1]["content"].startswith(now) and messages[1]["content"].endswith(" ".join(f"({i}) {' '.join(bare[i].split())}" for i, _o, _s in sents)):
                return [{"name": nt.TOOL_NAME, "arguments": {"sentences": [{"sentence": sents[0][0]}]}}]
        return [{"name": nt.TOOL_NAME, "arguments": {"sentences": []}}]

    (tmp_path / run.REQUEST_FLAG).write_text("narration")
    assert asyncio.run(run.serve_ops_flag(str(tmp_path), call=perfect, endpoint=EP)) is True
    raw = (tmp_path / run.RESULT_FILE).read_text()
    got = json.loads(raw)
    assert got["set"] == "narration" and got["mustCatch"] == sum(r["label"] == "must_catch" for r in rows) and got["keep"] == sum(r["label"] == "keep" for r in rows)
    assert got["falsePositives"] == 0 and got["caught"] == got["mustCatch"] and got["verdict"]["pass"]
    assert "nominee" not in raw and one_check.rule_mode(nt.RULE) == one_check.MODE_COUNT and nt.OVERRIDE.get() is None
    (tmp_path / run.REQUEST_FLAG).write_text("")  # an empty flag is still the speech set
    assert asyncio.run(run.serve_ops_flag(str(tmp_path), call=perfect, endpoint=EP)) is True
    assert json.loads((tmp_path / run.RESULT_FILE).read_text())["set"] == "speech"


def test_it_is_out_of_the_default_go_live_list_and_naming_it_puts_it_back(monkeypatch):
    """ORW-1679 went live after its dev measurement (precision 0.9). ORW-1531 (12-21): on the 12-20/21 kit capture its live precision was about 1 in 16, so it is back to count-only:
    as shipped it makes no call on a player turn; naming it in the go-live list makes it act (one rewrite) again. It goes back in only at 0.9 on live text."""
    from src.settings import DEFAULT_SETTINGS, _PRIOR_GO_LIVE_DEFAULTS
    assert nt.RULE not in DEFAULT_SETTINGS["game_one_check_go_live_rules"] and DEFAULT_SETTINGS["game_one_check_go_live_rules_version"] >= 5
    assert set(_PRIOR_GO_LIVE_DEFAULTS[-2]) == (set(DEFAULT_SETTINGS["game_one_check_go_live_rules"]) - {"predisplay-bed-claim", "predisplay-room-claim"}) | {nt.RULE}  # the outgoing default is kept, so a box that never edited its list is moved off it
    _settings(monkeypatch, game_one_check=True)
    call = _Call(2)
    _model(monkeypatch, call)
    assert one_check.rule_mode(nt.RULE) == one_check.MODE_COUNT and not _check(TEXT).findings and not call.bodies  # as shipped: counts, no call
    _settings(monkeypatch, game_one_check=True, game_one_check_go_live_rules=[nt.RULE])
    assert one_check.rule_mode(nt.RULE) == one_check.MODE_ONCE and len(_check(TEXT).findings) == 1  # named: one rewrite
