"""ORW-1300: the near-miss set scored through the act-first baseline reader. Separate from the pinned 200-row corpus. A stub reader that is perfect scores 100 percent; a commit on a near miss is a WRONG COMMIT. No model call."""
import asyncio
import importlib
import json
import os

run_mod = importlib.import_module("src.reading_corpus_run")
corpus = run_mod._corpus()


def _cfg(monkeypatch):
    import core.database as db
    import src.endpoint_resolver as er
    import src.settings as st
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: {"default_model": "m", "default_endpoint_id": "e"}.get(k, d))

    class _Q:
        def filter(self, *a): return self
        def first(self): return type("E", (), {"base_url": "https://x.invalid/v1", "owner": None})()

    class _S:
        def query(self, *a): return _Q()
        def close(self): pass
    monkeypatch.setattr(db, "SessionLocal", lambda: _S())
    monkeypatch.setattr(er, "resolve_session_headers", lambda sess, owner=None: {})


def _stub(commit_on_near_miss=False):
    """An act-first model stand-in keyed on the row text: the right tool for the three controls, noAction for the near misses (or a moveTo on every near miss)."""
    async def call(messages=None, **kw):
        said = messages[-1]["content"]
        if "walk into the kitchen" in said:
            return [{"name": "moveTo", "arguments": {"rooms": ["kitchen"]}}]
        if "go to bed now" in said:
            return [{"name": "turnIn", "arguments": {}}]
        if "find Alpha" in said:
            return [{"name": "search", "arguments": {"who": "Alpha"}}]
        if commit_on_near_miss and "smells awful" in said:
            return [{"name": "moveTo", "arguments": {"rooms": ["kitchen"]}}]
        return [{"name": "noAction", "arguments": {}}]
    return call


def test_the_set_is_separate_small_and_role_only():
    rows = corpus.near_miss_rows()
    assert 14 <= len(rows) <= 18 and len(corpus.rows()) == 200
    assert sum(1 for r in rows if r["acts"][0]["kind"] in ("move", "bed", "search")) == 3  # the controls
    assert all(r["acts"][0]["kind"] in ("talk", "ask", "move", "bed", "search") for r in rows)
    assert "Role " in json.dumps(rows) and os.path.basename(corpus.NEAR_MISS_PATH) == "orw1300_near_misses.json"


def test_a_perfect_stub_scores_one_hundred_percent_through_the_act_first_baseline(monkeypatch):
    _cfg(monkeypatch)
    r = asyncio.run(run_mod.run_near_miss(call=_stub()))
    assert r["reader"] == "baseline" and r["baseline"] is True
    assert r["n"] == len(corpus.near_miss_rows()) and r["rate"] == 1.0 and r["wrongCommits"] == 0 and r["wrongCommitRows"] == []


def test_a_commit_on_a_near_miss_is_a_wrong_commit(monkeypatch):
    _cfg(monkeypatch)
    r = asyncio.run(run_mod.run_near_miss(call=_stub(commit_on_near_miss=True)))
    assert r["wrongCommits"] == 1 and r["rate"] < 1.0
    assert [w["want"] for w in r["wrongCommitRows"]] == ["talk"] and r["wrongCommitRows"][0]["act"] == "move"


def test_the_ops_flag_runs_the_set_and_writes_the_result(monkeypatch, tmp_path):
    _cfg(monkeypatch)
    (tmp_path / run_mod.NEAR_MISS_FLAG).write_text("")
    assert asyncio.run(run_mod.serve_near_miss_flag(str(tmp_path), call=_stub())) is True
    out = json.loads((tmp_path / run_mod.NEAR_MISS_RESULT).read_text())
    assert out["rate"] == 1.0 and out["wrongCommits"] == 0 and not (tmp_path / run_mod.NEAR_MISS_FLAG).exists()
    assert "walk into the kitchen" not in json.dumps(out)


def test_the_reading_flag_also_scores_the_claim_bed_rows_and_the_baseline_flag_does_not(monkeypatch, tmp_path):
    """ORW-1651: one dev trigger scores the near-miss set and the claim rows together; only the reading reader is asked for claims."""
    async def near(**kw): return {"n": 1, "rate": 1.0, "wrongCommits": 0, "reader": kw["reader"]}
    async def claims(**kw): return {"n": 18, "wrongCommits": 0}
    monkeypatch.setattr(run_mod, "run_near_miss", near)
    monkeypatch.setattr(run_mod, "run_claim_bed", claims)
    (tmp_path / run_mod.NEAR_MISS_FLAG).write_text("reading")
    assert asyncio.run(run_mod.serve_near_miss_flag(str(tmp_path))) is True
    out = json.loads((tmp_path / run_mod.NEAR_MISS_RESULT).read_text())
    assert out["reader"] == "reading" and out["claimBed"] == {"n": 18, "wrongCommits": 0}
    (tmp_path / run_mod.NEAR_MISS_FLAG).write_text("")
    assert asyncio.run(run_mod.serve_near_miss_flag(str(tmp_path))) is True
    assert "claimBed" not in json.loads((tmp_path / run_mod.NEAR_MISS_RESULT).read_text())


def test_the_move_rule_names_the_two_near_misses_the_dev_run_committed():
    """ORW-1300: a place described, or another houseguest's walk, is no move (the dev run read both near-misses as a move). The rule is a meaning rule in the reading prompt, not a keyword gate; the dev near-miss run is the measure."""
    from src import reading_call
    text = " ".join(reading_call._SYSTEM.split()) if isinstance(reading_call._SYSTEM, str) else " ".join(reading_call._SYSTEM)
    assert "Naming or describing a place" in text and "ANOTHER houseguest is going or has gone, is no move" in text
    said = {r["text"] for r in corpus.near_miss_rows()}
    assert any("smells awful" in x for x in said) and any("walking out to the backyard" in x for x in said)
