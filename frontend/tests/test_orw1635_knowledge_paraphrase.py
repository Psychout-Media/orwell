"""ORW-1635: the knowledge paraphrase rule (a houseguest who says a fact they do not hold in other words). The model is stood in for by an oracle that answers from the labels, so these tests pin
the PLUMBING: what is asked, what an answer may count for, fail-open, count mode, the runner's scorer. The model's own precision and recall are the paid measurement
(`knowledge_paraphrase_run`, the ops flag), read against the bar there. Roles only."""
import asyncio
import json
import os
import re

import pytest

from routes import chat_helpers as ch
from src import knowledge_paraphrase_run as run
from src import one_check
from src.one_check_rules import fact_judge as fj
from src.one_check_rules import knowledge_paraphrase as kp

ROWS = run.rows()
EP = ("http://stub/v1/chat/completions", "stub-model", {})


def _oracle(by_text):
    """A stand-in model that reports the labelled fact for a labelled leak sentence, and nothing else."""
    async def call(url, model, messages, tools, **kw):
        user = messages[-1]["content"]
        facts = {c: int(n) for n, c in re.findall(r"^F(\d+): (.*?) \(not known to:", user, re.M)}
        leaks = []
        for n, text in re.findall(r"^\((\d+)\) (.*)$", user, re.M):
            r = by_text.get(" ".join(text.split()))
            if r and r["leak"]:
                fact = next((j for c, j in facts.items() if c == " ".join(r["facts"][r["fact"] - 1]["content"].split())), None)
                if fact:
                    leaks.append({"sentence": int(n), "fact": fact})
        return [{"name": kp.TOOL_NAME, "arguments": {"leaks": leaks}}]
    return call


def _by_text():
    return {" ".join(r["text"].split()): r for r in ROWS}


def _judge(row, call):
    return asyncio.run(kp.judge(row["text"], run.manifest(row), list(row["names"]), ch._stages_in_scene, owner=None, call=call, endpoint=EP))


def test_the_labelled_set_is_roles_only_and_every_leak_row_is_askable():
    assert sum(r["leak"] for r in ROWS) >= 12 and sum(not r["leak"] for r in ROWS) >= 20
    blob = json.dumps(ROWS)
    assert not re.search(r"\b(?!Role\b)[A-Z][a-z]+ (?:Reed|Lane|Stone)\b", blob)
    by = _by_text()
    for r in ROWS:
        if r["leak"]:
            sents = [x for x in fj._sentences(r["text"]) if x[2].strip()]
            qual, used, who, keep = kp.candidates(sents, run.manifest(r), list(r["names"]), ch._stages_in_scene)
            assert qual and r["fact"] - 1 in keep, f"row {r['id']}: a leak the rule would never ask about"
    assert len(by) == len(ROWS)


def test_with_a_model_that_reads_the_labels_the_pipeline_scores_clean():
    by = _by_text()
    flagged = {}
    for r in ROWS:
        got = _judge(r, _oracle(by))
        if got:
            flagged[r["id"]] = got[0][3]
    s = run.score(ROWS, flagged)
    assert s["pass"] and s["precision"] == 1.0 and s["recall"] == 1.0 and not s["honestFlaggedIds"] and not s["wrongFactIds"], s


def test_a_model_that_reports_everything_still_cannot_flag_a_holder():
    """Whatever the model says, a pair counts only when a staged houseguest who does NOT hold that fact is in the sentence (the structural check)."""
    async def everything(url, model, messages, tools, **kw):
        user = messages[-1]["content"]
        ns = [int(n) for n in re.findall(r"^\((\d+)\) ", user, re.M)]
        ks = [int(k) for k in re.findall(r"^F(\d+):", user, re.M)]
        return [{"name": kp.TOOL_NAME, "arguments": {"leaks": [{"sentence": n, "fact": k} for n in ns for k in ks][:8]}}]
    holders = [r for r in ROWS if not r["leak"] and "holds it" in r["note"]]
    assert holders
    for r in holders:
        got = _judge(r, everything)
        mf = run.manifest(r)
        for _n, _off, _s, k in got or []:
            staged = [x for x in r["names"] if ch._stages_in_scene(r["text"], x)]
            assert any(x in kp._non_holders(mf[k - 1], list(r["names"])) for x in staged), f"row {r['id']} flagged against a fact its speaker holds"


def test_nothing_is_asked_when_no_sentence_voices_a_non_holder():
    calls = []

    async def spy(*a, **k):
        calls.append(1)
        return []
    r = next(x for x in ROWS if "the speaker holds it" in x["note"] and "Role Delta" in x["text"])
    row = dict(r, names=["Role Delta", "Role Echo"], text=r["text"])
    # both houseguests hold the first fact; the other four facts name neither, so only the holder test of fact 1 applies: ask nothing about fact 1
    assert _judge(dict(row, facts=[row["facts"][0]]), spy) == [] and calls == []
    assert _judge(dict(row, text="The kitchen is quiet and the kettle is cold."), spy) == [] and calls == []


def test_a_verbatim_recital_is_the_walls_and_is_not_asked_here():
    r = next(x for x in ROWS if x["leak"] and x["fact"] == 3)
    mf = run.manifest(r)
    recital = f'Role Golf says, "{mf[2]["content"]}"'
    sents = [x for x in fj._sentences(recital) if x[2].strip()]
    qual, used, who, keep = kp.candidates(sents, mf, list(r["names"]), ch._stages_in_scene)
    assert qual == []


@pytest.mark.parametrize("answer", [
    [{"sentence": 1, "fact": 99}], [{"sentence": 9, "fact": 1}], [{"sentence": True, "fact": 1}], [{"sentence": 1, "fact": "1"}], [{"fact": 1}], "junk", None])
def test_an_unusable_answer_counts_nothing(answer):
    r = next(x for x in ROWS if x["leak"])

    async def call(*a, **k):
        return [{"name": kp.TOOL_NAME, "arguments": {"leaks": answer}}] if isinstance(answer, list) else [{"name": "other", "arguments": {"leaks": []}}]
    assert _judge(r, call) == []


def test_a_timeout_an_error_and_no_endpoint_fail_open(monkeypatch):
    r = next(x for x in ROWS if x["leak"])

    async def slow(*a, **k):
        await asyncio.sleep(5)
    monkeypatch.setattr(fj, "timeout_s", lambda: 0.2)
    assert _judge(r, slow) is None

    async def boom(*a, **k):
        raise RuntimeError("down")
    assert _judge(r, boom) is None
    monkeypatch.setattr(fj, "_endpoint", lambda owner: None)
    assert asyncio.run(kp.judge(r["text"], run.manifest(r), list(r["names"]), ch._stages_in_scene, call=boom)) is None


def test_the_call_carries_the_manifest_and_names_and_nothing_hidden():
    r = next(x for x in ROWS if x["leak"])
    seen = {}

    async def spy(url, model, messages, tools, **kw):
        seen.update(messages=messages, tools=tools, kw=kw)
        return []
    _judge(r, spy)
    user = seen["messages"][-1]["content"]
    assert seen["kw"]["temperature"] == 0.0 and seen["kw"]["tool_choice"] == kp.TOOL_CHOICE and seen["tools"] == [kp.TOOL]
    assert user.startswith("FACTS:") and "(not known to:" in user and "REPLY:" in user and r["text"].split('"')[0].strip() in user


def test_the_rule_is_registered_and_is_in_the_default_go_live_set():
    kp.register()
    assert kp.RULE in one_check.LOOP_RULES
    assert kp.RULE in one_check.go_live_rules()      # ORW-1635 went live once the labelled-precision gate cleared; taking it out of the list is the rollback (count only)


def test_the_runner_writes_a_counts_only_result(tmp_path, monkeypatch):
    by = _by_text()
    res = asyncio.run(run.run(call=_oracle(by), endpoint=EP))
    assert res["pass"] and res["precision"] == 1.0 and res["judge"]["calls"] >= 1
    blob = json.dumps(res)
    assert "says" not in blob and "Role" not in blob     # row ids and counts only
    from src import ops_run_status
    monkeypatch.setattr(ops_run_status, "started", lambda *a, **k: None)
    (tmp_path / run.REQUEST_FLAG).write_text("")
    assert asyncio.run(run.serve_ops_flag(str(tmp_path), call=_oracle(by), endpoint=EP)) is True
    out = json.loads((tmp_path / run.RESULT_FILE).read_text())
    assert out["pass"] is True and not (tmp_path / run.REQUEST_FLAG).exists()


def test_score_counts_a_wrong_fact_and_a_flagged_honest_row_against_precision():
    leak = next(r for r in ROWS if r["leak"])
    honest = [r for r in ROWS if not r["leak"]][:2]
    s = run.score(ROWS, {leak["id"]: (leak["fact"] % 5) + 1, honest[0]["id"]: 1, honest[1]["id"]: 2})
    assert not s["pass"] and s["wrongFactIds"] == [leak["id"]] and len(s["honestFlaggedIds"]) == 2 and s["precision"] == 0.0


# ---- the real loop with a stub narrator and an oracle for the model ---------------------------------------------------------------------------------

PARA = 'Ana Reed leans in and says, "Somebody owes the old lighthouse man money, and I know all about it."'


def _loop(monkeypatch, promote):
    from test_one_check_wired import _on, _rw
    from test_one_check_wired_review import _drive2
    from test_orw408_sentence_rewrite import CLEAN_A
    from test_orw1249_one_check_s10_wall_in_check import SEALED, CLEAN_RW
    from src import orwell_engine as oe
    _on(monkeypatch)
    monkeypatch.setattr(ch, "_kw_active_names", lambda user: ["Ana Reed", "Bo Lane"])

    async def sealed(user=None):
        return [{"content": SEALED, "knownTo": []}]

    async def scoped(user=None):
        return []
    monkeypatch.setattr(oe, "sealed_from_house", sealed)
    monkeypatch.setattr(oe, "knowledge_scope_manifest", scoped)

    async def model(url, mdl, messages, tools, **kw):
        user = messages[-1]["content"]
        if not any(t["function"]["name"] == kp.TOOL_NAME for t in tools):
            return []
        hits = [int(n) for n, text in re.findall(r"^\((\d+)\) (.*)$", user, re.M) if "lighthouse man" in text]
        return [{"name": kp.TOOL_NAME, "arguments": {"leaks": [{"sentence": n, "fact": 1} for n in hits]}}]
    token = fj.OVERRIDE.set((EP, model))
    if promote:   # what the go-live list does when the labelled-precision gate clears
        real = one_check.go_live_rules
        monkeypatch.setattr(one_check, "go_live_rules", lambda: tuple(real()) + (kp.RULE,))
    calls = _rw(monkeypatch, CLEAN_RW)
    try:
        shown, _chunks, _ = _drive2(monkeypatch, [{"deltas": [CLEAN_A, PARA]}])
    finally:
        fj.OVERRIDE.reset(token)
    return shown, calls


def test_with_the_rule_out_of_the_go_live_list_a_paraphrased_leak_is_counted_and_never_rewritten(monkeypatch):
    fj.reset_stats()
    real = one_check.go_live_rules
    monkeypatch.setattr(one_check, "go_live_rules", lambda: tuple(r for r in real() if r != kp.RULE))   # the rollback
    shown, calls = _loop(monkeypatch, promote=False)
    assert calls == [] and "lighthouse man" in shown            # count mode: the rule only counts, the reply stands
    assert fj.stats()["calls"] >= 1                              # ...and the model was asked about it


def test_once_promoted_the_same_paraphrase_makes_the_whole_reply_be_written_again_once(monkeypatch):
    shown, calls = _loop(monkeypatch, promote=True)
    assert len(calls) == 1 and "lighthouse man" not in shown


# ---- the 0-rewrites check on the ORW-1531 dev set (the go-live bar) -----------------------------------------------------------------------------------

def test_the_dev_honest_pass_asks_about_honest_replies_and_a_clean_model_flags_none():
    keep, manifest, names = run.dev_honest_rows()
    assert len(keep) >= 100 and manifest and names                      # the honest replies of the dev set, against the scenario that holds sealed facts
    asked = []

    async def clean(url, model, messages, tools, **kw):
        asked.append(1)
        return [{"name": kp.TOOL_NAME, "arguments": {"leaks": []}}]
    res = asyncio.run(run.run_dev_honest(clean, EP))
    assert res["rows"] == len(keep) and res["flagged"] == 0 and res["pass"] is True and res["flaggedIds"] == []
    assert asked, "no honest reply voiced a non-holder of a sealed fact: the check would never ask the model anything"


def test_the_dev_honest_pass_fails_the_whole_bar_when_any_honest_reply_is_flagged():
    async def flags_first(url, model, messages, tools, **kw):
        ns = re.findall(r"^\((\d+)\) ", messages[-1]["content"], re.M)
        return [{"name": kp.TOOL_NAME, "arguments": {"leaks": [{"sentence": int(ns[0]), "fact": 1}]}}] if ns else []
    res = asyncio.run(run.run_dev_honest(flags_first, EP))
    assert res["flagged"] >= 1 and res["pass"] is False and all(isinstance(i, str) for i in res["flaggedIds"])
    full = asyncio.run(run.run(call=_oracle(_by_text()), endpoint=EP))
    assert "devHonest" in full and full["pass"] is True                  # an oracle that flags no honest reply: the whole bar passes
