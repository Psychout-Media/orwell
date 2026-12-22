"""gate_runs.py: offline, no rig, no model. A fixture accuracy report is read to the gate table; each planted fault flips exactly its gate.
Run: python3 -m pytest scripts/live-run/test_gate_runs.py"""
import json, os, sys
import pytest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gate_runs as g  # noqa: E402


def report(**kw):
    r = {"turns": 150, "shadowTurns": 140, "shadowMiss": {"auto-confide": {"turns": 1, "rate": 0.0071}}, "overseerWouldPull": {}, "sentencesCut": 0, "redoTurns": 3, "redoRate": 0.02}
    r.update(kw)
    return r


def by(rows, part):
    return [x for x in rows if part in x["gate"]]


def test_healthy_season_passes_everything():
    rows = g.gates_for("shadow", report()) + g.gates_for("stitch", report())
    assert [x["status"] for x in rows] == ["PASS"] * 8
    assert {x["releases"] for x in rows} >= {"overseer-a/orw1299-remove-claimcommit", "overseer-a/orw1310-remove-overseer", "overseer-a/orw1306-remove-stitching"}


def test_each_fault_flips_only_its_gate():
    r = report(shadowMiss={"auto-expose-secret": {"turns": 2, "rate": 0.0143}, "claim-commit:a": {"turns": 0, "rate": 0.0}, "claim-commit:b": {"turns": 3, "rate": 0.0214}})
    st = {x["gate"]: x["status"] for x in g.gates_for("shadow", r)}
    assert st["shadow miss: expose"] == "FAIL" and st["shadow miss: claimcommit"] == "FAIL"
    assert st["shadow miss: alliance"] == st["shadow miss: confide"] == st["shadow miss: trade"] == "PASS"
    ov = by(g.gates_for("shadow", report(overseerWouldPull={"advance": 2})), "overseer")[0]
    assert ov["status"] == "FAIL" and "advance 2" in ov["value"]
    assert [x["status"] for x in g.gates_for("stitch", report(sentencesCut=1))] == ["FAIL", "PASS"]
    assert [x["status"] for x in g.gates_for("stitch", report(redoTurns=8))] == ["PASS", "FAIL"]


def test_redo_gate_reads_the_unrounded_share():
    assert g.gates_for("stitch", report(turns=101, redoTurns=5))[1]["status"] == "PASS"   # 4.95%
    assert g.gates_for("stitch", report(turns=100, redoTurns=5))[1]["status"] == "FAIL"   # exactly 5%


def test_too_few_read_turns_is_not_a_pass():
    rows = g.gates_for("shadow", report(shadowTurns=40))
    assert [x["status"] for x in by(rows, "shadow miss")] == ["NOT-MEASURED"] * 5
    assert g.gates_for("shadow", {})[-1]["status"] == "NOT-MEASURED"


def test_dry_run_parses_fixture_without_a_rig(tmp_path, capsys):
    f = tmp_path / "r.json"
    f.write_text(json.dumps([{"user": "u", "season": "s", "report": report(overseerWouldPull={"x": 1})}]))
    assert g.main(["--dry-run", "--fixture", str(f)]) == 1
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "FAIL" in out and "orw1299-remove-alliance" in out
    assert g.main(["--dry-run"]) == 0
    f.write_text("{}")
    assert g.main(["--dry-run", "--fixture", str(f)]) == 2


def test_argument_validation(tmp_path):
    with pytest.raises(SystemExit):
        g.main(["--fixture", "x.json"])
    with pytest.raises(SystemExit):
        g.main(["--read-only", str(tmp_path)])
    with pytest.raises(SystemExit):
        g.main(["--slot", "3"])


def test_read_only_reads_the_newest_season_from_a_ledger(tmp_path):
    rows = [{"ts": 10 + i, "session": "s", "sentencesCut": 0, "counters": {"shadow-turns": 1}} for i in range(120)]
    (tmp_path / "orwell_sync_ledger.json").write_text(json.dumps({"u": rows}))
    assert g.main(["--read-only", str(tmp_path), "--season", "shadow"]) == 0
