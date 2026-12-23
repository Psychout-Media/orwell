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
    (tmp_path / "settings.json").write_text(json.dumps(g.DEV_DEFAULTS))
    assert g.main(["--read-only", str(tmp_path), "--season", "stitch"]) == 2  # a re-read has no start read of the dials, so ORW-1306 is NOT-MEASURED


def ov(rows):
    return by(rows, "overseer")[0]


def test_overseer_gate_needs_shadow_at_both_reads():
    ok = ov(g.gates_for("shadow", report(), ("shadow", "shadow")))
    assert ok["status"] == "PASS"
    start = ov(g.gates_for("shadow", report(), ("active", "shadow")))
    assert start["status"] == "NOT-MEASURED" and "start" in start["value"] and "active" in start["value"]
    end = ov(g.gates_for("shadow", report(), ("shadow", "off")))
    assert end["status"] == "NOT-MEASURED" and "end" in end["value"]
    missing = ov(g.gates_for("shadow", report(), (None, "shadow")))
    assert missing["status"] == "NOT-MEASURED" and "missing" in missing["value"]
    # a lever pulled while shadow was NOT vouched for is still not a measurement
    assert ov(g.gates_for("shadow", report(overseerWouldPull={"x": 1}), ("shadow", "off")))["status"] == "NOT-MEASURED"
    assert ov(g.gates_for("shadow", report(overseerWouldPull={"x": 1}), ("shadow", "shadow")))["status"] == "FAIL"


def test_read_mode_from_settings_files(tmp_path):
    p = tmp_path / "s.json"
    assert g.read_mode(str(p)) is None
    p.write_text(json.dumps({"overseer_mode": "shadow"}))
    assert g.read_mode(str(p)) == "shadow"
    p.write_text(json.dumps({"other": 1}))
    assert g.read_mode(str(p)) is None
    p.write_text("not json")
    assert g.read_mode(str(p)) is None


def test_read_only_has_no_start_read_so_overseer_gate_is_not_measured(tmp_path):
    rows = [{"ts": 10 + i, "session": "s", "sentencesCut": 0, "counters": {"shadow-turns": 1}} for i in range(120)]
    (tmp_path / "orwell_sync_ledger.json").write_text(json.dumps({"u": rows}))
    (tmp_path / "settings.json").write_text(json.dumps({"overseer_mode": "shadow"}))
    assert g.main(["--read-only", str(tmp_path), "--season", "shadow"]) == 2


def test_season_two_writes_the_dev_defaults_explicitly():
    assert g.SEASONS["stitch"]["settings"] == {"overseer_mode": "active", "game_shadow_extractors": None}


def test_dev_defaults_read_back_at_both_ends_pass_the_stitch_gates():
    assert g.dials_problem(g.DEV_DEFAULTS, dict(g.DEV_DEFAULTS), dict(g.DEV_DEFAULTS)) is None


def test_shadow_left_on_at_either_end_makes_the_stitch_gates_not_measured():
    on = {"overseer_mode": "shadow", "game_shadow_extractors": None}
    for start, end, label in ((on, dict(g.DEV_DEFAULTS), "start"), (dict(g.DEV_DEFAULTS), on, "end")):
        why = g.dials_problem(g.DEV_DEFAULTS, start, end)
        assert why and label in why
        rows = g.gates_for("stitch", {"turns": 120, "sentencesCut": 0, "redoTurns": 0}, dev_problem=why)
        assert [x["status"] for x in rows] == ["NOT-MEASURED", "NOT-MEASURED"]


def test_a_missing_dials_read_makes_the_stitch_gates_not_measured():
    assert "missing" in g.dials_problem(g.DEV_DEFAULTS, None, dict(g.DEV_DEFAULTS))


def test_read_dials_missing_file_and_bad_json(tmp_path):
    assert g.read_dials(str(tmp_path / "none.json")) is None
    p = tmp_path / "s.json"; p.write_text("not json")
    assert g.read_dials(str(p)) is None
    p.write_text(json.dumps({"overseer_mode": "active"}))
    assert g.read_dials(str(p)) == {"overseer_mode": "active", "game_shadow_extractors": None}
