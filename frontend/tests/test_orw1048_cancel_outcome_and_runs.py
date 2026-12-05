"""ORW-1048: a deliberately cancelled update is its own outcome (not failed), and the admin API lists the last 5 runs."""
import importlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
needs_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="bash required")
aos = importlib.import_module("routes.admin_ops_status_routes")


def _status(tmp_path, call):
    ops = tmp_path / "ops"
    script = f'export ORWELL_OPS_DIR="{ops}"; source "{DEPLOY}/orwell-ops-progress.sh"; ops_progress_init update 5; {call}'
    subprocess.run(["bash", "-c", script], check=True, capture_output=True, text=True, timeout=30)
    return json.loads((ops / "update-status.json").read_text())


@needs_bash
def test_cancel_writes_ok_null_and_cancelled_never_failed(tmp_path):
    st = _status(tmp_path, 'ops_progress_cancel "stopped before it started"')
    assert st["ok"] is None and st["outcome"] == "cancelled" and st["running"] is False
    assert "FAILED" not in st["message"] and st["message"].startswith("CANCELLED")


@needs_bash
def test_real_failure_and_success_keep_their_outcomes(tmp_path):
    st = _status(tmp_path, 'ops_progress_fail "boom"')
    assert st["ok"] is False and st["outcome"] == "failed" and st["message"].startswith("FAILED")
    assert _status(tmp_path / "b", 'ops_progress_done "done"')["outcome"] == "ok"


def test_deferral_abort_says_cancelled_and_exits_clean():
    src = (DEPLOY / "orwell-live-game.sh").read_text()
    i = src.index("_update_defer_abort() {")
    block = src[i:i + 900]
    assert "CANCELLED" in block and "exit 0" in block and "FAILED" not in block


def test_reader_keeps_null_ok_and_reports_outcome(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    ops = tmp_path / "ops"
    ops.mkdir()
    (ops / "update-status.json").write_text(json.dumps(
        {"action": "update", "step": 0, "total": 5, "message": "CANCELLED: x", "running": False, "ok": None, "error": "", "ts": "t"}))
    s = aos._read_status("update")
    assert s["ok"] is None and s["outcome"] == "cancelled"
    # an older file with no outcome field and ok:false still reads as failed
    (ops / "update-status.json").write_text(json.dumps({"action": "update", "running": False, "ok": False, "error": "e"}))
    assert aos._read_status("update")["outcome"] == "failed"


def _rec(t, res, rc, to):
    return (f"== orwell-update.sh run record {t}: result={res} exit={rc} from=aaaaaaaaaaaa to={to} "
            "requested_ref=branch-tip deferral=none deferred_seconds=0 revert=none duration_seconds=3 pid=1 ==\n")


def _hdr(t):
    return (f"== orwell-update.sh invoked {t}: user=u uid=0 ssh=none argv=[] force=0 mode=normal "
            "rollback=0 set-token=0 no-restart=0 ref=none pid=1 ==\n")


def test_update_runs_last_five_newest_first_with_cancelled_and_header_only(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    log = ""
    for n in range(1, 5):                                    # four ok runs, noise between
        log += _hdr(f"2026-01-0{n}T10:00:00+00:00") + "some output\n" + _rec(f"2026-01-0{n}T10:01:00+00:00", "ok", 0, f"sha{n}")
    log += _hdr("2026-01-05T10:00:00+00:00") + _rec("2026-01-05T10:00:05+00:00", "cancelled", 0, "sha4")
    log += _hdr("2026-01-06T10:00:00+00:00") + _rec("2026-01-06T10:02:00+00:00", "failed", 1, "sha4")
    log += _hdr("2026-01-07T10:00:00+00:00")                 # header only: still waiting / killed
    (tmp_path / "ops-update.log").write_text(log)
    runs = aos.update_runs()
    assert len(runs) == 5
    assert [r["outcome"] for r in runs] == ["deferred", "failed", "cancelled", "ok", "ok"]
    assert runs[0]["time"].startswith("2026-01-07")
    assert runs[2]["time"].startswith("2026-01-05") and runs[2]["sha"] == "sha4"
    assert set(runs[0]) == {"time", "sha", "outcome"}


def test_update_runs_tolerates_old_format_missing_and_junk(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    assert aos.update_runs() == []
    (tmp_path / "ops-update.log").write_text(
        "\n== orwell update · 2025-12-01T00:00:00+00:00 (bash /x/orwell-update.sh) ==\nlegacy line\n\x00\xff junk\n== not a header ==\n")
    runs = aos.update_runs()
    assert runs == [{"time": "2025-12-01T00:00:00+00:00", "sha": "", "outcome": "deferred"}]


def test_ops_status_endpoint_returns_update_runs(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTH_ENABLED", "false")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    (tmp_path / "ops-update.log").write_text(_hdr("2026-02-01T00:00:00+00:00") + _rec("2026-02-01T00:00:09+00:00", "ok", 0, "abc123"))
    app = FastAPI()
    app.include_router(aos.setup_admin_ops_status_routes())
    d = TestClient(app).get("/api/admin/ops-status").json()
    assert d["updateRuns"] == [{"time": "2026-02-01T00:00:00+00:00", "sha": "abc123", "outcome": "ok"}]
