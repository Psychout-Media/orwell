"""ORW-1543: a triggered run replaces the old result when it starts; after a restart it reads interrupted, never as the old result."""
import asyncio
import json

from src import ops_run_status
from src import reading_corpus_run as rcr


def _read(tmp_path):
    return json.loads((tmp_path / rcr.RESULT_FILE).read_text())


def test_the_old_result_is_gone_while_the_run_is_going(tmp_path, monkeypatch):
    (tmp_path / rcr.RESULT_FILE).write_text(json.dumps({"finishedAt": "old", "correct": 1}))
    (tmp_path / rcr.REQUEST_FLAG).write_text("")
    seen = []

    async def fake_run(limit=0, **k):
        seen.append(_read(tmp_path))
        return {"correct": 2}

    monkeypatch.setattr(rcr, "run", fake_run)
    assert asyncio.run(rcr.serve_ops_flag(str(tmp_path))) is True
    assert seen[0]["status"] == "running" and "finishedAt" not in seen[0] and "correct" not in seen[0]
    assert _read(tmp_path)["correct"] == 2 and "status" not in _read(tmp_path)


def test_a_run_cut_off_by_a_restart_reads_interrupted(tmp_path):
    ops_run_status.started(str(tmp_path), rcr.RESULT_FILE)
    ops_run_status.mark_interrupted(str(tmp_path), rcr.RESULT_FILE)
    got = _read(tmp_path)
    assert got["status"] == "interrupted" and got["finishedAt"] and got["startedAt"]


def test_a_finished_or_missing_result_is_left_alone(tmp_path):
    ops_run_status.mark_interrupted(str(tmp_path), rcr.RESULT_FILE)
    assert not (tmp_path / rcr.RESULT_FILE).exists()
    (tmp_path / rcr.RESULT_FILE).write_text('{"correct": 3}')
    ops_run_status.mark_interrupted(str(tmp_path), rcr.RESULT_FILE)
    assert _read(tmp_path) == {"correct": 3}
