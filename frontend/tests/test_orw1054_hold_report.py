"""ORW-1054: the hold report counts hold runs per phase, finds runs of identical player messages, flags five or more, and prints aggregates only. Invented lines; roles only."""
import importlib.util
import json
import pathlib
import sqlite3
import subprocess
import sys

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "hold_report.py"
spec = importlib.util.spec_from_file_location("hold_report", SCRIPT)
hr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hr)


def _line(phase, user, n, cap=150):
    return f"[orwell] production holds {phase} for user={user} - not due yet (message {n}/{cap}); the house stays social"


def test_hold_runs_take_the_largest_counter_and_split_runs_when_the_counter_restarts():
    lines = [_line("nominations", "u1", n) for n in (1, 2, 3)] + [_line("nominations", "u1", 1), _line("nominations", "u1", 2)] + [_line("eviction", "u1", 4), "noise"]
    out = hr.hold_runs(lines)
    assert out["nominations"] == {"runs": 2, "max_held": 3}
    assert out["eviction"] == {"runs": 1, "max_held": 4}


def test_two_users_are_separate_runs():
    out = hr.hold_runs([_line("premiere", "u1", 1), _line("premiere", "u2", 1), _line("premiere", "u1", 2)])
    assert out["premiere"] == {"runs": 2, "max_held": 2}


def test_identical_runs_ignore_case_and_spacing_and_other_sessions():
    msgs = {"s1": ["Hang out  until production calls"] * 3 + ["hang out until production calls", "something else"], "s2": ["x", "y"]}
    assert hr.identical_runs(msgs) == [4]


def test_flag_at_five():
    assert hr.report([], {"s": ["same"] * 5})["flag"] is True
    assert hr.report([], {"s": ["same"] * 4})["flag"] is False


def test_the_script_prints_aggregates_only(tmp_path):
    log = tmp_path / "fe.log"
    log.write_text("\n".join(_line("veto", "u1", n) for n in (1, 2)) + "\n")
    db = tmp_path / "app.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE chat_messages (id TEXT, session_id TEXT, role TEXT, content TEXT, metadata TEXT, timestamp TEXT, seq INTEGER)")
    for i in range(5):
        con.execute("INSERT INTO chat_messages VALUES (?,?,?,?,?,?,?)", (f"m{i}", "s1", "user", "a very particular invented request", None, f"2026-12-01 00:00:0{i}", i))
    con.commit()
    con.close()
    p = subprocess.run([sys.executable, str(SCRIPT), "--log", str(log), "--db", str(db)], capture_output=True, text=True, check=True)
    out = json.loads(p.stdout)
    assert out["phases"]["veto"] == {"runs": 1, "max_held": 2}
    assert out["longest_identical_player_run"] == 5 and out["flag"] is True
    assert "particular" not in p.stdout and "u1" not in p.stdout


def test_a_settings_file_is_refused(tmp_path):
    p = subprocess.run([sys.executable, str(SCRIPT), "--log", str(tmp_path / "settings.json"), "--db", str(tmp_path / "app.db")], capture_output=True, text=True)
    assert p.returncode != 0 and "refused" in (p.stderr + p.stdout)
