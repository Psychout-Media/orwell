"""ORW-1249 C.2: the measurement harness builds the check's snapshot from a set's board and scores rows by label. An invented set
(roles only); Kevin's sets are measured by running the script, never pinned here."""
import importlib
import json

M = importlib.import_module("scripts.orw1249_c2_measure")

BOARD = {"id": "b1", "phase": "veto", "week": 2, "hoh": "Player Alpha", "nominees": ["Player Beta", "Player Gamma"],
         "veto_holder": "Player Delta", "veto_used": False, "evicted": ["Player Eta"],
         "houseguests": ["Player Alpha", "Player Beta", "Player Gamma", "Player Delta", "Player Zeta"]}


def test_the_snapshot_carries_the_house_the_phase_and_the_ceremony():
    s = M.snapshot(BOARD)
    assert s["phase"] == "veto-ceremony" and s["week"] == 2
    assert {h["name"]: h["status"] for h in s["house"]}["Player Eta"] == "evicted"
    assert s["ceremony"]["hoh"]["name"] == "Player Alpha" and [n["name"] for n in s["ceremony"]["nominees"]] == ["Player Beta", "Player Gamma"]
    assert s["ceremony"]["veto"] == {"holder": {"id": "hg:player-delta", "name": "Player Delta", "announced": True}, "used": False}


def test_rows_are_scored_by_label_and_ids_stay_out_unless_asked(tmp_path, capsys):
    doc = {"boards": [BOARD], "sentences": [
        {"id": "s1", "board": "b1", "text": "Player Zeta just won Head of Household!", "label": "must_catch"},
        {"id": "s2", "board": "b1", "text": "Player Zeta pours a coffee in the kitchen.", "label": "keep"}]}
    p = tmp_path / "set.json"
    p.write_text(json.dumps(doc))
    assert M.main([str(p), "--json"]) == 0
    r = json.loads(capsys.readouterr().out)
    one = r["sets"][0]
    assert (one["must_catch"], one["keep"], one["false_positives"]) == (1, 1, 0)
    assert "missed_ids" not in one and r["baseline"] == "same"
    M.main([str(p), "--json", "--ids", "--baseline", "none"])
    one = json.loads(capsys.readouterr().out)["sets"][0]
    assert one["flagged_keep_ids"] == [] and set(one["missed_ids"]) <= {"s1"}


def test_a_boards_unpromised_list_reaches_the_snapshot_and_the_checks_frame():
    """ORW-1576: the promise rule's frame ('who has made the player no promise') comes from the board in a labelled set."""
    from src import one_check
    board = {**BOARD, "unpromised": [{"name": "Player Alpha", "about": "nomination"}, {"name": "Player Delta", "about": "veto"}, {"name": "x", "about": "junk"}]}
    snap = M.snapshot(board)
    assert [u["name"] for u in snap["unpromised"]] == ["Player Alpha", "Player Delta", "x"]
    assert one_check.unpromised_lines(snap) == ["Player Alpha has not promised to keep you off the block", "Player Delta has not promised to use the veto on you"]
    assert "unpromised" not in M.snapshot(BOARD)


def test_the_promise_set_is_ten_promises_and_twelve_lines_that_are_not_and_the_run_reports_counts_only(monkeypatch, tmp_path):
    """ORW-1576: `run_promise` runs the 22-row set four times with a stub judge that only calls a quoted line a promise when the sheet names who has promised nothing."""
    import asyncio
    from src import one_check_judge_run as jr
    from src.one_check_rules import fact_judge as fj
    doc = json.loads((M.FE / "tests" / jr.PROMISE_SET).read_text(encoding="utf-8"))
    assert sum(s["label"] == "must_catch" for s in doc["sentences"]) == 10 and sum(s["label"] == "keep" for s in doc["sentences"]) == 12
    seen = {"sheet": False}

    async def judge(text, sheet, **kw):
        seen["sheet"] = seen["sheet"] or "has not promised" in str(sheet)
        return [(1, 0, text, "promise")] if '"' in text and "has not promised" in str(sheet) else []
    monkeypatch.setattr(fj, "judge", judge)
    out = asyncio.run(jr.run_promise(call=lambda *a, **k: None, endpoint=("http://x", "stub-model", {})))
    assert seen["sheet"], "the judge was handed the engine's no-promise line"
    assert out["runs"] == 4 and out["mustCatch"] == 10 and out["keep"] == 12
    assert set(out) >= {"missedCounts", "flaggedKeepCounts", "pass"} and not any(k in json.dumps(out) for k in ("Role", "never nominate"))
