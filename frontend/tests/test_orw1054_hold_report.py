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


def test_the_doctor_prints_the_last_days_holds_and_flags_a_repeated_line(tmp_path):
    """The doctor's own function, run for real over a journal stub and a database: an old repeat is outside the day, a recent one warns."""
    import os
    import sqlite3
    import subprocess
    import sys

    from test_orw1207_doctor_turn_health import _fn

    root = pathlib.Path(__file__).resolve().parents[2]
    db = tmp_path / "app.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE chat_messages (session_id TEXT, role TEXT, content TEXT, seq INTEGER, timestamp TEXT)")
    for i in range(6):
        con.execute("INSERT INTO chat_messages VALUES ('s', 'user', 'old line', ?, datetime('now', '-3 days'))", (i,))
    con.execute("INSERT INTO chat_messages VALUES ('s', 'user', 'a fresh line', 9, datetime('now'))")
    con.commit()
    (tmp_path / "journalctl").write_text("#!/bin/sh\necho 'x production holds nominations for user=u - not due yet (message 12/150); the house stays social'\n")
    (tmp_path / "journalctl").chmod(0o755)

    def run():
        script = f'info() {{ echo "INFO $*"; }}\nwarn() {{ echo "WARN $*"; }}\nAPP_DIR={root}\n' + _fn("hold_report_check") + "\nhold_report_check\n"
        env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", ORWELL_APP_DB=str(db), ORWELL_PYTHON=sys.executable)
        return subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env, timeout=60).stdout

    out = run()
    assert out.startswith("INFO") and "nominations 12" in out and "repeated player line 0" in out, out
    for i in range(10, 15):
        con.execute("INSERT INTO chat_messages VALUES ('s', 'user', 'next', ?, datetime('now'))", (i,))
    con.commit()
    out = run()
    assert out.startswith("WARN") and "repeated player line 5" in out and "next" not in out.split("line 5")[1], out


def test_a_phase_held_past_the_bound_flags_and_one_at_the_bound_does_not():
    at = [_line("eviction", "u1", n) for n in range(1, hr.HOLD_BOUND + 1)]
    out = hr.report(at, {})
    assert out["phases"]["eviction"]["max_held"] == hr.HOLD_BOUND and out["over_bound"] == [] and out["flag"] is False
    out = hr.report(at + [_line("eviction", "u1", hr.HOLD_BOUND + 1)], {})
    assert out["over_bound"] == ["eviction"] and out["flag"] is True
    assert "held past the bound: eviction" in hr.plain_line(out) and hr.plain_line(out).startswith("FLAG")


def test_the_premiere_has_its_own_longer_bound_and_an_override_applies_to_every_phase():
    long_premiere = [_line("premiere", "u1", n) for n in range(1, 101)]
    out = hr.report(long_premiere, {})
    assert out["over_bound"] == [] and out["phase_bounds"] == {"premiere": hr.PHASE_BOUNDS["premiere"]}, out
    assert "premiere 100 (flag past 60, premiere 120)" in hr.plain_line(out)
    assert hr.report(long_premiere + [_line("premiere", "u1", hr.PHASE_BOUNDS["premiere"] + 1)], {})["over_bound"] == ["premiere"]
    assert hr.report(long_premiere, {}, bound=80)["over_bound"] == ["premiere"], "a --bound override is one line for every phase"


def test_the_bound_sits_above_the_premiere_window_and_below_the_safety_release():
    """The bound only flags: normal play (the 48-message premiere window, the 50 largest measured) never reaches it, and a stuck clock is flagged before the 150 release frees it."""
    from routes import chat_helpers as ch
    assert 50 < hr.HOLD_BOUND, "the largest hold measured in real play (11-19 to 11-25) must not flag"
    assert ch._PREMIERE_SOCIAL_MESSAGES < hr.HOLD_BOUND < ch._PRODUCTION_HOLD_CAP
    assert all(hr.HOLD_BOUND <= b < ch._PRODUCTION_HOLD_CAP for b in hr.PHASE_BOUNDS.values()), "a phase bound flags before the safety release frees the event"


def test_fail_exits_one_only_when_the_report_flags(tmp_path):
    db = tmp_path / "app.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE chat_messages (id TEXT, session_id TEXT, role TEXT, content TEXT, metadata TEXT, timestamp TEXT, seq INTEGER)")
    con.commit()
    con.close()
    log = tmp_path / "fe.log"
    log.write_text("\n".join(_line("nominations", "u1", n) for n in range(1, 31)) + "\n")
    ok = subprocess.run([sys.executable, str(SCRIPT), "--log", str(log), "--db", str(db), "--fail"], capture_output=True, text=True)
    assert ok.returncode == 0 and json.loads(ok.stdout)["flag"] is False, ok.stdout
    low = subprocess.run([sys.executable, str(SCRIPT), "--log", str(log), "--db", str(db), "--fail", "--bound", "20"], capture_output=True, text=True)
    assert low.returncode == 1 and json.loads(low.stdout)["over_bound"] == ["nominations"], low.stdout
    plain = subprocess.run([sys.executable, str(SCRIPT), "--log", str(log), "--db", str(db), "--bound", "20"], capture_output=True, text=True)
    assert plain.returncode == 0, "without --fail the doctor reads the FLAG word, never the exit code"


def test_the_doctor_warns_when_a_phase_is_held_past_the_bound(tmp_path):
    import os

    from test_orw1207_doctor_turn_health import _fn

    root = pathlib.Path(__file__).resolve().parents[2]
    db = tmp_path / "app.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE chat_messages (session_id TEXT, role TEXT, content TEXT, seq INTEGER, timestamp TEXT)")
    con.commit()
    con.close()
    n = hr.HOLD_BOUND + 1
    (tmp_path / "journalctl").write_text(f"#!/bin/sh\necho 'x production holds veto-ceremony for user=u - not due yet (message {n}/150); the house stays social'\n")
    (tmp_path / "journalctl").chmod(0o755)
    script = f'info() {{ echo "INFO $*"; }}\nwarn() {{ echo "WARN $*"; }}\nAPP_DIR={root}\n' + _fn("hold_report_check") + "\nhold_report_check\n"
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", ORWELL_APP_DB=str(db), ORWELL_PYTHON=sys.executable)
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env, timeout=60).stdout
    assert out.startswith("WARN") and f"veto-ceremony {n}" in out and "held past" in out, out
