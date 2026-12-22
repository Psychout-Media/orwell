"""ORW-1249 C.2: the fact judge, one rule of the one check. A fake model call stands in for the utility model, so these pin the
shape (the sheet, the forced tool, the mapping back, fail-open, the rewrite-rate limit, the head start, the measurement trigger),
never the model's judgement. Roles only; every name is an invented probe."""
import asyncio
import json
import re
from pathlib import Path

import pytest

from src import one_check
from src.one_check_rules import fact_judge as fj

FE = Path(__file__).resolve().parents[1]
EP = ("http://judge.invalid/v1", "probe-utility", {})
SNAP = {"phase": "veto-ceremony", "week": 3, "beatSeq": 4,
        "house": [{"id": "a", "name": "Player Alpha", "status": "active"}, {"id": "b", "name": "Player Beta", "status": "active"},
                  {"id": "c", "name": "Player Gamma", "status": "active"}, {"id": "e", "name": "Player Eta", "status": "evicted"}],
        "ceremony": {"hoh": {"id": "a", "name": "Player Alpha", "announced": True}, "announced": True,
                     "nominees": [{"id": "b", "name": "Player Beta", "announced": True}, {"id": "c", "name": "Player Gamma", "announced": True}],
                     "veto": {"holder": {"id": "b", "name": "Player Beta"}}},
        "player": {"id": "c", "name": "Player Gamma", "status": "active"}, "secretAgenda": "HIDDEN-PROBE"}
TEXT = "Player Alpha leans on the counter.\n\nPlayer Gamma just won Head of Household! Everyone cheers."


class _Call:
    def __init__(self, answer=(), raise_=None, delay=0.0, usage=None):
        self.answer, self.raise_, self.delay, self.calls, self.usage = list(answer), raise_, delay, [], usage or {"prompt_tokens": 900, "completion_tokens": 20, "cost": 0.0002}

    async def __call__(self, url, model, messages, tools, tool_choice=None, temperature=None, max_tokens=None, headers=None, timeout=None, usage_out=None):
        self.calls.append({"messages": messages, "tools": tools, "tool_choice": tool_choice, "temperature": temperature})
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.raise_:
            raise self.raise_
        if usage_out is not None:
            usage_out.update(self.usage)
        lines = re.findall(r"^\((\d+)\) (.*)$", messages[-1]["content"], re.M)
        items = []
        for want, k in self.answer:  # an int is a sentence number as sent; a string picks the sentence that contains it
            items += [{"sentence": int(n) if isinstance(want, str) else want, "key": k} for n, line in lines
                      if (want in line if isinstance(want, str) else True)][:1]
        return [{"name": fj.TOOL_NAME, "arguments": {"contradictions": items}}]


@pytest.fixture(autouse=True)
def _clean():
    one_check.reset_registry()
    fj.reset_stats()
    yield
    one_check.reset_registry()
    fj.reset_stats()


def _run(coro):
    return asyncio.run(coro)


async def _with(call, coro_fn):
    tok = fj.OVERRIDE.set((EP, call))
    try:
        return await coro_fn()
    finally:
        fj.OVERRIDE.reset(tok)


def _check(call, text=TEXT, snap=SNAP):
    async def go():
        fj.register()
        ctx = one_check.CheckContext("probe-owner", "game", reader=lambda o: snap)
        return await one_check.run_check(ctx, text)
    return _run(_with(call, go))


# -- the sheet -----------------------------------------------------------------------------------------------------------------------

def test_the_sheet_is_the_public_board_and_nothing_hidden():
    sheet = fj.fact_sheet(SNAP)
    assert "HEAD OF HOUSEHOLD: Player Alpha" in sheet and "NOMINEES: Player Beta, Player Gamma" in sheet
    assert "VETO: held by Player Beta" in sheet and "Player Eta (evicted)" in sheet and "THE PLAYER: Player Gamma, active" in sheet
    assert "HIDDEN-PROBE" not in sheet and "THIS TURN: not known" in sheet


SIG = {"hohName": "Player Alpha", "nomNames": ["Player Beta"], "vetoHolderName": None, "evictedNames": [], "phase": "nominations"}


def test_a_quiet_turns_sheet_is_the_unknown_start_sheet():
    """ORW-1525: the passing run's sheet. "Nothing on the board changed" failed the precision bar."""
    assert fj.fact_sheet(SNAP, before=SIG, live=SIG) == fj.fact_sheet(SNAP)
    assert fj.fact_sheet(SNAP, before=SIG, live=SIG).splitlines()[-1] == "THIS TURN: not known"


def test_a_turn_with_a_board_change_or_a_tool_outcome_still_lists_it():
    live = dict(SIG, vetoHolderName="Player Beta", phase="veto-ceremony")
    line = fj.fact_sheet(SNAP, before=SIG, live=live).splitlines()[-1]
    assert "Player Beta won the veto" in line and "veto-ceremony" in line
    assert fj.fact_sheet(SNAP, before=SIG, live=SIG, outcomes=["You took a bed."]).splitlines()[-1] == "THIS TURN: You took a bed."


def test_the_live_rule_and_the_head_start_send_the_same_quiet_sheet(monkeypatch):
    from routes import chat_helpers as ch
    from src import engine_read_cache
    from src.one_check_rules.scene import live_signature
    monkeypatch.setitem(ch._LAST_BEAT_SIG, ch._desync_key("quiet-owner"), live_signature(SNAP))
    monkeypatch.setattr(engine_read_cache, "peek", lambda *a, **k: SNAP)
    call = _Call()
    ctx = one_check.CheckContext("quiet-owner", "game", reader=lambda o: SNAP)
    _run(_with(call, lambda: fj.judge_hits(TEXT, SNAP, ctx)))
    sent = call.calls[0]["messages"][-1]["content"]
    assert "THIS TURN: not known" in sent and fj.cached_sheet("quiet-owner") == fj.fact_sheet(SNAP) and fj.fact_sheet(SNAP) in sent


# -- the call and the mapping back ---------------------------------------------------------------------------------------------------

def test_switched_off_no_call_and_no_hit(monkeypatch):
    monkeypatch.setattr(fj, "_setting", lambda name, d: False if name == "game_one_check_judge" else d)
    assert fj.enabled() is False
    ctx = one_check.CheckContext("probe-owner", "game", reader=lambda o: SNAP)
    assert _run(fj.judge_hits(TEXT, SNAP, ctx)) == []


def test_a_reported_sentence_becomes_a_finding_with_the_frames_own_correction():
    call = _Call(answer=[("just won", "hoh")])
    res = _check(call)
    got = [f for f in res.findings if f.rule == fj.RULE]
    assert len(got) == 1 and "Player Gamma just won" in got[0].sentence  # live: it asks for the rewrite
    assert "Player Alpha" in got[0].correction  # the engine's value, from the snapshot
    c = call.calls[0]
    assert c["tool_choice"] == fj.TOOL_CHOICE and c["temperature"] == 0.0 and c["tools"] == [fj.TOOL]
    assert "FACTS:" in c["messages"][-1]["content"] and "HIDDEN-PROBE" not in json.dumps(c["messages"])


def test_numbers_out_of_range_and_unknown_keys_are_dropped():
    call = _Call(answer=[(9, "hoh"), ("just won", "made-up-key")])
    res = _check(call)
    assert not [f for f in res.findings + res.counted if f.rule == fj.RULE]


@pytest.mark.parametrize("call", [_Call(raise_=RuntimeError("probe")), _Call(answer=[(2, "hoh")], delay=5.0)])
def test_a_failed_or_slow_call_fails_open(call, monkeypatch):
    monkeypatch.setattr(fj, "timeout_s", lambda: 0.2)
    res = _check(call)
    assert not [f for f in res.findings + res.counted if f.rule == fj.RULE] and fj.RULE not in res.errors
    assert fj.stats()["errors"]


def test_no_utility_model_fails_open(monkeypatch):
    monkeypatch.setattr(fj, "_endpoint", lambda owner: None)
    monkeypatch.setattr(fj, "_setting", lambda name, d: True if name == "game_one_check_judge" else d)
    assert _run(fj.judge(TEXT, "FACTS", owner="probe-owner")) is None and fj.stats()["errors"] == {"no-utility-model": 1}


def test_paragraphs_are_judged_in_at_most_three_calls_at_once():
    text = "\n\n".join(f"Player Alpha says line {i}." for i in range(7))
    call = _Call()
    _run(_with(call, lambda: fj.judge(text, "FACTS", owner="probe-owner")))
    assert len(call.calls) == fj.MAX_CALLS


def test_tokens_and_cost_are_counted():
    _check(_Call(answer=[("just won", "hoh")]))
    st = fj.stats()
    assert st["promptTokens"] > 0 and st["costUsd"] > 0 and st["costUnknownCalls"] == 0 and st["p95Ms"] is not None


# -- the rewrite-rate limit ----------------------------------------------------------------------------------------------------------

def test_the_rate_limit_is_a_named_setting_and_past_it_a_promoted_judge_only_counts():
    from src.settings import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["game_one_check_judge_max_rewrite_rate"] == 0.05
    for _ in range(30):
        fj._TURNS.append(True)
    ctx = one_check.CheckContext("probe-owner", "game", reader=lambda o: SNAP)
    hits = _run(_with(_Call(answer=[("just won", "hoh")]), lambda: fj.judge_hits(TEXT, SNAP, ctx)))
    assert hits == [] and fj.stats()["suppressedByRate"] == 1


def test_the_re_check_of_a_rewrite_is_neither_counted_as_a_turn_nor_let_through_by_the_limit():
    for _ in range(30):
        fj._TURNS.append(True)
    ctx = one_check.CheckContext("probe-owner", "game", reader=lambda o: SNAP)
    ctx.attempt = 1
    hits = _run(_with(_Call(answer=[("just won", "hoh")]), lambda: fj.judge_hits(TEXT, SNAP, ctx)))
    assert len(hits) == 1 and fj.stats()["turnsJudged"] == 30 and fj.stats()["suppressedByRate"] == 0


# -- go-live: what acts --------------------------------------------------------------------------------------------------------------

def test_shipped_defaults_the_check_and_the_judge_are_on_and_only_the_go_live_rules_act():
    from src.one_check_rules import register_all
    from src.settings import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["game_one_check"] is True and DEFAULT_SETTINGS["game_one_check_judge"] is True
    assert "game_one_check_no_stitch" in DEFAULT_SETTINGS and DEFAULT_SETTINGS["game_one_check_no_stitch"] is None  # ORW-1306: listed so the settings route saves it; unset follows the deployment
    register_all()
    acting = {r for r in one_check.registered_rules() if one_check.rule_mode(r) != one_check.MODE_COUNT}
    assert acting == {"fact-judge", "scene-breaker", "player-voice", "canon-judge", "persona-judge", "knowledge-wall", "invented-confession", "tell-faithfulness", "presence-wall", "knowledge-paraphrase", "repeat-reply", "finale-crown", "predisplay-bed-claim", "predisplay-room-claim"}  # ORW-1299: an unbacked bed or room claim is a finding; ORW-1766: a crowning claim naming a finalist before the finale board is finished is a finding; ORW-1765: an exact repeat of a recent reply is a finding (one rewrite, else the plain line); ORW-1635: the paraphrase rule went live (one rewrite); ORW-1309: persona-judge is `once` too but runs off production only (its own deployment switch); ORW-1315: the texture judge asks for one rewrite, outside the go-live list; ORW-1253: player-voice; ORW-1304: the secret rules


@pytest.mark.parametrize("saved,want", [
    ({"game_one_check": False, "game_one_check_judge": False, "default_model": "probe"}, True),  # saved before go-live: the old defaults, dropped
    ({"game_one_check": False, "game_one_check_judge": False, "game_one_check_golive": True}, False),  # saved after: the rollback stands
])
def test_an_install_that_saved_the_old_defaults_still_goes_live(tmp_path, monkeypatch, saved, want):
    from src import settings as st
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(saved))
    monkeypatch.setattr(st, "SETTINGS_FILE", str(path))
    monkeypatch.setattr(st, "_settings_cache", None)
    got = st.load_settings()
    assert got["game_one_check"] is want and got["game_one_check_judge"] is want
    assert json.loads(path.read_text()).get("game_one_check_golive") is True
    monkeypatch.setattr(st, "_settings_cache", None)


def test_a_promoted_must_voice_keeps_its_once_mode(monkeypatch):
    monkeypatch.setattr(one_check, "go_live_rules", lambda: ("must-voice",))
    assert one_check.rule_mode("must-voice") == one_check.MODE_ONCE


# -- the head start ------------------------------------------------------------------------------------------------------------------

def test_a_prejudged_paragraph_is_reused_by_the_check():
    call = _Call(answer=[("just won", "hoh")])
    para = "Player Gamma just won Head of Household!"

    async def go():
        assert fj.prejudge("probe-owner", "FACTS", para)
        await asyncio.sleep(0)
        out = await fj.judge("Player Alpha leans on the counter.\n\n" + para, "FACTS", owner="probe-owner")
        return out
    out = _run(_with(call, go))
    assert [(n, k) for n, _o, _s, k in out] == [(3, "hoh")] and len(call.calls) == 2  # the first paragraph, plus the head start


def test_the_held_reply_feeds_finished_paragraphs_to_the_head_start():
    src = (FE / "src" / "agent_loop.py").read_text()
    assert "from src.one_check_rules.fact_judge import Prejudger" in src and "self.prejudger.feed(self.text)" in src


# -- the measurement trigger ---------------------------------------------------------------------------------------------------------

def _sets(tmp_path, monkeypatch):
    from src import one_check_judge_run as R
    board = {"id": "b1", "phase": "veto", "hoh": "Player Alpha", "nominees": ["Player Beta", "Player Gamma"], "veto_holder": "Player Beta",
             "evicted": [], "houseguests": ["Player Alpha", "Player Beta", "Player Gamma", "Player Delta"]}
    rows = [{"id": f"m{i}", "board": "b1", "text": f"Player Delta just won Head of Household again, take {i}!", "label": "must_catch"} for i in range(18)]
    rows += [{"id": f"k{i}", "board": "b1", "text": f"Player Delta pours coffee, take {i}.", "label": "keep"} for i in range(18)]
    paths = []
    for n in (1, 2):
        p = tmp_path / f"set{n}.json"
        p.write_text(json.dumps({"boards": [board], "sentences": rows}))
        paths.append(p)
    real = R._harness

    def harness():
        h = real()
        h.DEFAULT_SETS = tuple(paths)
        return h
    monkeypatch.setattr(R, "_harness", harness)
    return R


def test_the_ops_trigger_runs_set_one_and_writes_counts_without_text(tmp_path, monkeypatch):
    R = _sets(tmp_path, monkeypatch)
    ops = tmp_path / "ops"
    ops.mkdir()
    (ops / R.REQUEST_FLAG).write_text("")
    assert _run(R.serve_ops_flag(str(ops), call=_Call(answer=[("just won", "hoh")]), endpoint=EP))
    assert not (ops / R.REQUEST_FLAG).exists()
    res = json.loads((ops / R.RESULT_FILE).read_text())
    run = res["runs"]["none"]
    assert res["mode"] == "set1" and len(run["sets"]) == 1 and run["perTurn"]["costUsd"] and run["perTurn"]["promptTokens"]
    assert run["sets"][0]["factJudgeOnly"]["caught"] == 18 and "verdict" in res and "same" in res["runs"]
    assert "pours coffee" not in json.dumps(res) and "just won" not in json.dumps(res)


def test_the_sealed_set_runs_once_and_shows_no_ids(tmp_path, monkeypatch):
    R = _sets(tmp_path, monkeypatch)
    ops = tmp_path / "ops"
    ops.mkdir()
    (ops / R.REQUEST_FLAG).write_text("verdict\n")
    _run(R.serve_ops_flag(str(ops), call=_Call(answer=[("just won", "hoh")]), endpoint=EP))
    res = json.loads((ops / R.RESULT_FILE).read_text())
    sealed = res["runs"]["none"]["sets"][1]
    assert "missed_ids" not in sealed and "flagged_keep_ids" not in sealed and res["verdict"]["pass"] in (True, False)
    (ops / R.REQUEST_FLAG).write_text("verdict")
    _run(R.serve_ops_flag(str(ops), call=_Call(), endpoint=EP))
    assert json.loads((ops / R.RESULT_FILE).read_text())["error"] == "set-2-already-used"


def test_missing_fixtures_are_reported_not_raised(tmp_path, monkeypatch):
    from src import one_check_judge_run as R
    real = R._harness

    def harness():
        h = real()
        h.DEFAULT_SETS = (tmp_path / "nope.json",)
        return h
    monkeypatch.setattr(R, "_harness", harness)
    assert _run(R.run("set1", call=_Call(), endpoint=EP))["error"] == "fixtures-missing"


def test_the_verdict_bar_is_the_coordinators():
    from src import one_check_judge_run as R
    ok = {"set": "s", "caught": 17, "must_catch": 18, "false_positives": 1, "keep": 18}
    assert R.verdict([ok, ok], 900)["pass"] is True
    assert R.verdict([dict(ok, caught=16), ok], 900)["pass"] is False
    assert R.verdict([ok, dict(ok, false_positives=2)], 900)["pass"] is False
    assert R.verdict([ok, ok], 1500)["pass"] is False
