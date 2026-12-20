"""ORW-1274 (TC-0.15) slice 2: the classifier that fills `newfacts.jsonl`, run as a dev ops trigger.

One model call per reply. The fixture (five replies, records and hand labels, written before any classifier existed) is scored by agreement on its 30 items (the bar is 90%); the season's
replies in `turn-records.jsonl` are classified once each and appended to `newfacts.jsonl`, which the season report reads. The model is a stub here; the 90% bar itself is one dev run.
Name-agnostic: roles only."""
import asyncio
import json
import os

import pytest

from src import newfacts_run as nf
from src import orwell_accuracy_report as acc


def _answer(facts):
    return json.dumps({"facts": [{"kind": k, "fact": "x", "record": r} for k, r in facts]})


def _perfect(row):
    """The answer that matches the hand labels: per kind, introduced facts of which `recorded` point at a record."""
    facts = []
    for kind in nf.KINDS:
        n_i, n_r = row["labels"][kind]
        facts += [(kind, 1 if i < n_r else None) for i in range(n_i)]
    return _answer(facts)


class Model:
    """A stub of the model call: answers by the reply text it was handed."""
    def __init__(self, by_reply=None, fail=False, junk=False):
        self.by_reply, self.fail, self.junk, self.calls = by_reply or {}, fail, junk, []

    async def __call__(self, url, model, messages, **kw):
        self.calls.append((url, model, kw))
        if self.fail:
            raise RuntimeError("down")
        if self.junk:
            return "no json here"
        user = messages[-1]["content"]
        for text, ans in self.by_reply.items():
            if text in user:
                return ans
        return _answer([])


def _fixture_model(**over):
    rows = nf.fixture_rows()
    m = Model({r["reply"]: _perfect(r) for r in rows})
    m.by_reply.update(over)
    return m


EP = ("http://x.invalid", "stub-model", {})


def test_the_fixture_has_five_replies_and_thirty_items_with_hand_labels():
    rows = nf.fixture_rows()
    assert len(rows) == 5 and all(set(r["labels"]) == set(nf.KINDS) for r in rows)
    got = {r["id"]: [{"kind": k, "recorded": i < r["labels"][k][1]} for k in nf.KINDS for i in range(r["labels"][k][0])] for r in rows}
    a = nf.agreement(rows, got)
    assert (a["items"], a["agree"], a["pass"]) == (30, 30, True)


def test_a_perfect_classifier_passes_and_it_took_five_calls():
    m = _fixture_model()
    out = asyncio.run(nf.run(call=m, endpoint=EP, events=[], out_path=os.devnull))
    assert out["fixture"]["agreement"] == 1.0 and out["pass"] is True and out["modelCalls"] == 5 and len(m.calls) == 5
    assert all(kw["temperature"] == 0 for _, _, kw in m.calls)


def test_a_classifier_that_misses_facts_fails_the_bar():
    rows = nf.fixture_rows()
    m = _fixture_model(**{rows[0]["reply"]: _answer([]), rows[3]["reply"]: _answer([])})   # two replies read as having no new facts
    out = asyncio.run(nf.run(call=m, endpoint=EP, events=[], out_path=os.devnull))
    assert out["fixture"]["agreement"] < 0.9 and out["pass"] is False
    assert any(x["reply"] == 1 and x["kind"] == "room-detail" and x["what"] == "introduced" and x["want"] == 2 and x["got"] == 0 for x in out["fixture"]["mismatches"])


def test_a_new_room_detail_with_no_record_counts_zero_of_one():
    facts = nf.parse(_answer([("room-detail", None)]), 0)
    assert facts == [{"kind": "room-detail", "recorded": False}]


def test_a_record_number_outside_the_list_is_no_record_and_other_kinds_are_dropped():
    assert nf.parse(_answer([("commitment", 3), ("commitment", 1), ("stance", 1), ("room-detail", True)]), 2) == [
        {"kind": "commitment", "recorded": False}, {"kind": "commitment", "recorded": True}, {"kind": "room-detail", "recorded": False}]


@pytest.mark.parametrize("raw", ["no json", "{\"facts\": 3}", "", None, "{bad"])
def test_an_unreadable_answer_is_none(raw):
    assert nf.parse(raw, 2) is None


def test_an_unreadable_or_failed_reply_disagrees_on_every_item_and_is_never_counted():
    rows = nf.fixture_rows()
    assert nf.agreement(rows, {r["id"]: None for r in rows})["agree"] == 0   # a missing answer matches nothing, not even a label of zero
    out = asyncio.run(nf.run(call=Model(fail=True), endpoint=EP, events=[{"t": "reply", "m": "a", "ts": 1.0, "text": "r"}], out_path=os.devnull))
    assert out["season"]["classified"] == 0 and out["season"]["unreadable"] == 1 and out["pass"] is False


def test_the_seasons_replies_are_classified_once_and_appended_for_the_report(tmp_path):
    out_path = tmp_path / "newfacts.jsonl"
    ev = [{"t": "reply", "m": "m1", "ts": 100.0, "text": "reply one"}, {"t": "rec", "m": "m1", "ts": 100.1, "kind": "room-detail", "text": "a chipped teapot"},
          {"t": "reply", "m": "m2", "ts": 130.0, "text": "reply two"}]
    m = _fixture_model(**{"reply one": _answer([("room-detail", 1), ("commitment", None)]), "reply two": _answer([])})
    out = asyncio.run(nf.run(call=m, endpoint=EP, events=ev, out_path=str(out_path)))
    assert out["modelCalls"] == 5 + 2 and out["season"] == {"classified": 2, "unreadable": 0, "stillPending": 0, "introduced": 2, "recorded": 1, "share": 0.5}
    lines = [json.loads(x) for x in out_path.read_text().splitlines()]
    assert [x["m"] for x in lines] == ["m1", "m2"] and lines[0]["records"] == ["a chipped teapot"] and lines[0]["facts"] == [
        {"kind": "room-detail", "recorded": True}, {"kind": "commitment", "recorded": False}]
    # a second run reads nothing new: no model call for those replies
    m2 = _fixture_model()
    again = asyncio.run(nf.run(call=m2, endpoint=EP, events=ev, out_path=str(out_path)))
    assert again["modelCalls"] == 5 and again["season"]["classified"] == 0
    # and the season report reads what was written
    s = acc.newfacts_summary(str(out_path), 0, 1e9)
    assert (s["introduced"], s["recorded"], s["replies"], s["share"]) == (2, 1, 2, 0.5)


def test_the_cap_is_one_model_call_per_reply_and_a_limit(tmp_path):
    ev = [{"t": "reply", "m": f"m{i}", "ts": float(i), "text": f"reply {i}"} for i in range(10)]
    m = _fixture_model()
    out = asyncio.run(nf.run(call=m, endpoint=EP, events=ev, out_path=str(tmp_path / "n.jsonl"), limit=4))
    assert out["modelCalls"] == 5 + 4 and out["season"]["classified"] == 4 and out["season"]["stillPending"] == 6


def test_the_prompt_has_no_sample_lines_and_names_the_three_kinds():
    sysmsg = nf._SYSTEM
    assert all(k in sysmsg for k in nf.KINDS)
    for r in nf.fixture_rows():   # nothing the fixture says is quoted in the prompt
        for sentence in r["reply"].split(". "):
            assert sentence[:40] not in sysmsg


def test_the_ops_flag_is_consumed_and_the_result_written_without_game_text(tmp_path, monkeypatch):
    monkeypatch.setenv("ORWELL_TTFW_FILE", str(tmp_path / "ttfw.jsonl"))
    monkeypatch.setenv("ORWELL_TURN_RECORDS_FILE", str(tmp_path / "turn-records.jsonl"))
    (tmp_path / "turn-records.jsonl").write_text(json.dumps({"t": "reply", "m": "m1", "ts": 5.0, "text": "a secret-looking reply text"}) + "\n")
    ops = tmp_path / "ops"
    ops.mkdir()
    (ops / nf.REQUEST_FLAG).write_text("")
    assert asyncio.run(nf.serve_ops_flag(str(ops), call=_fixture_model(), endpoint=EP)) is True
    assert not (ops / nf.REQUEST_FLAG).exists()
    res = json.loads((ops / nf.RESULT_FILE).read_text())
    assert res["pass"] is True and res["season"]["classified"] == 1 and "finishedAt" in res
    assert "secret-looking" not in (ops / nf.RESULT_FILE).read_text()
    assert asyncio.run(nf.serve_ops_flag(str(ops), call=_fixture_model(), endpoint=EP)) is False   # no flag, nothing runs


def test_the_watcher_is_started_by_the_app():
    here = os.path.dirname(os.path.dirname(__file__))
    assert "newfacts_run.watch_ops_flag()" in open(os.path.join(here, "app.py"), encoding="utf-8").read()


def test_the_kit_week_script_drops_the_same_flag_and_reads_the_same_result():
    # ORW-1274: scripts/live-run/week.sh asks the running front end to classify the week's replies; if either name drifts the kit would wait for nothing
    from pathlib import Path
    text = (Path(__file__).resolve().parents[2] / "scripts" / "live-run" / "week.sh").read_text()
    assert nf.REQUEST_FLAG in text and nf.RESULT_FILE in text
    assert "newfacts.jsonl" in text and "RIG_NEWFACTS" in text
