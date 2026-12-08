"""ORW-1531: the canon judge's measurement runs inside the app over a labelled set (stubbed model here; no real calls)."""
import asyncio
import collections
import json

from src import one_check_canon_run as run_mod
from src.one_check_rules import canon_judge as cj

EP = ("http://model.invalid/v1", "stub", {})


def _doc():
    with open(run_mod.FIXTURE, encoding="utf-8") as fh:
        return json.load(fh)


def _stub(report):
    async def call(url, model, messages, tools, **kw):
        return [{"name": cj.TOOL_NAME, "arguments": {"contradictions": report(messages[1]["content"])}}]
    return call


def test_the_set_has_both_kinds_of_row_over_scenes_with_facts():
    doc = _doc()
    labels = collections.Counter(r["label"] for r in doc["rows"])
    assert labels["must_catch"] >= 30 and labels["keep"] >= 30
    assert len({r["id"] for r in doc["rows"]}) == len(doc["rows"])
    for row in doc["rows"]:
        scene = doc["scenes"][row["scene"]]
        assert scene["entries"] and cj.established_lines({"house": doc["house"]}, scene, row["text"])


def test_a_judge_that_flags_everything_fails_on_precision_and_is_never_held_back():
    ev = asyncio.run(run_mod.run(call=_stub(lambda body: [{"sentence": 1, "fact": 1}]), endpoint=EP))
    # past 20 turns the live rule stops acting on its findings; the measurement must keep counting them
    assert ev["caught"] == ev["mustCatch"] and ev["falsePositives"] == ev["keep"] and ev["calls"] == ev["mustCatch"] + ev["keep"]
    assert ev["verdict"]["pass"] is False and ev["errors"] == {}


def test_a_failed_call_is_counted_not_read_as_clean():
    async def boom(*a, **k):
        raise RuntimeError("down")
    ev = asyncio.run(run_mod.run(call=boom, endpoint=EP))
    assert ev["errors"] == {"RuntimeError": ev["mustCatch"] + ev["keep"]} and ev["verdict"]["pass"] is False


def test_the_trigger_file_runs_once(tmp_path):
    assert asyncio.run(run_mod.serve_ops_flag(str(tmp_path), call=_stub(lambda b: []), endpoint=EP)) is False
    (tmp_path / run_mod.REQUEST_FLAG).write_text("")
    assert asyncio.run(run_mod.serve_ops_flag(str(tmp_path), call=_stub(lambda b: []), endpoint=EP)) is True
    assert not (tmp_path / run_mod.REQUEST_FLAG).exists()
    out = json.loads((tmp_path / run_mod.RESULT_FILE).read_text())
    assert out["caught"] == 0 and out["finishedAt"] and cj.OVERRIDE.get() is None
