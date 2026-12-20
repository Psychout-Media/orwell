"""ORW-1026: the doctor shows the failures the front end swallowed and what its belts did."""
import json
import os
import subprocess

from test_orw1207_doctor_turn_health import _fn, _ledger, _turns

from src import failsoft_counter as fc


def _run(fn, env):
    script = 'info() { echo "INFO $*"; }\nwarn() { echo "WARN $*"; }\nDEGRADED_REASONS=()\nAPP_DIR=/x\n' + _fn(fn) + f"\n{fn}\n"
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=dict(os.environ, **env), timeout=30)
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_a_swallowed_failure_reaches_the_doctor_through_the_file_the_app_writes(tmp_path, monkeypatch):
    path = tmp_path / "failsoft.json"
    monkeypatch.setenv("ORWELL_FAILSOFT_FILE", str(path))
    fc.reset_for_tests()
    fc.note("agent_loop:role_site:1", ValueError("a private line"))
    out = _run("swallowed_failures_check", {"ORWELL_FAILSOFT_FILE": str(path)})
    fc.reset_for_tests()
    assert "1 at 1 places" in out and "agent_loop:role_site:1 1 (ValueError)" in out, out
    assert "private line" not in path.read_text() + out


def test_no_file_says_the_app_cannot_write_it(tmp_path):
    # The front end creates the file at start (ensure_file), so a missing file is not "nothing failed".
    out = _run("swallowed_failures_check", {"ORWELL_FAILSOFT_FILE": str(tmp_path / "x.json")})
    assert "no counts file (x.json)" in out and "cannot write" in out, out


def test_the_turn_health_lines_name_the_belts_that_fired_stood_down_and_dropped(tmp_path):
    rows = _turns(0, 3)
    rows[0]["beltsFired"] = {"auto-record-scene": 2}
    rows[1]["counters"] = {"stood-down:e22-guard": 1, "dropped:auto-record": 1, "reading-disposed": 5}
    out = _run("turn_health_check", _ledger(tmp_path, rows))
    assert "belts fired: auto-record-scene 2" in out, out
    line = next(l for l in out.splitlines() if "stood down or dropped" in l)
    assert "stood-down:e22-guard 1" in line and "dropped:auto-record 1" in line and "reading-disposed" not in line


def test_a_stand_down_is_counted_on_the_turn(monkeypatch):
    from routes import chat_helpers as ch
    from src import orwell_sync_ledger as led
    seen = []
    monkeypatch.setattr(led, "note_counter", lambda user, name, n=1: seen.append(name))
    ch._note_belt_outcome("orw1026", "stood-down:e22-guard")
    assert seen == ["stood-down:e22-guard"]
