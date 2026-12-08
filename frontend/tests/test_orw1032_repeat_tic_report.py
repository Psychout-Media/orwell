"""ORW-1032: the repeats-and-tics report is read-only, prints aggregates only, and counts tics, nearby and far repeats, and re-asked questions, on a synthetic box (invented lines,
roles only)."""
import datetime as dt
import importlib.util
import json
import pathlib
import sqlite3
import subprocess
import sys

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "repeat_tic_report.py"
spec = importlib.util.spec_from_file_location("repeat_tic_report", SCRIPT)
rt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rt)

T0 = 1_764_590_000_000
STORY = "The houseguest tells you again that the other one talked to him behind the kitchen door."
ASK = "So what is your verdict on the plan for tonight?"


def _iso(ms):
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).replace(tzinfo=None).isoformat(sep=" ")


@pytest.fixture
def box(tmp_path):
    db = tmp_path / "app.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, owner TEXT)")
    con.execute("CREATE TABLE chat_messages (id TEXT, session_id TEXT, role TEXT, content TEXT, metadata TEXT, timestamp TEXT, seq INTEGER)")
    replies = [
        STORY + " He says it flat, arms crossed.",           # 1: the story; two tics
        ASK + " <think>hidden plan</think>",                 # 2: the question
        "She shrugs. " + ASK,                                # 3: re-asked (within 3 replies); one tic
        "Quiet evening. Nobody talks much.",                 # 4
        "Lights dim.", "Someone yawns.", "The pool hums.", "A door shuts.",  # 5-8: filler, pushes the story more than 5 replies back
        STORY,                                               # 9: the story retold, far back (8 replies)
        "Eyebrows up, a beat, then she says it evenly.",     # 10: tics, and no repeat
    ]
    seq = 0
    for i, text in enumerate(replies):
        seq += 1
        con.execute("INSERT INTO chat_messages VALUES (?,?,?,?,?,?,?)", (f"u{i}", "s1", "user", "go on", None, _iso(T0 + i * 60_000), seq))
        seq += 1
        con.execute("INSERT INTO chat_messages VALUES (?,?,?,?,?,?,?)", (f"a{i}", "s1", "assistant", text, None, _iso(T0 + i * 60_000 + 5_000), seq))
    con.commit()
    con.close()
    return str(db)


def test_counts(box):
    r = rt.report(box)
    assert r["replies"] == 10 and r["sessions"] == 1
    assert r["tics"]["T1"]["replies"] == 2
    assert r["tics"]["T2"]["replies"] == 1 and r["tics"]["T4"]["replies"] == 1
    assert r["tics"]["T3"]["replies"] == 1 and r["tics"]["T5"]["replies"] == 1 and r["tics"]["T8"]["replies"] == 1
    assert r["tics"]["T2"]["replyShare"] == 0.1
    assert r["repeats"] == {"repliesWithRepeat": 1, "repeatedSentences": 1, "close": 0, "far": 1}
    assert r["reasked"] == {"repliesWithReask": 1, "questions": 1}


def test_the_window_counts_only_replies_inside_it_but_earlier_replies_are_history(box):
    r = rt.report(box, since=_iso(T0 + 8 * 60_000))
    assert r["replies"] == 2
    assert r["repeats"]["repliesWithRepeat"] == 1  # the story told before the window is still history


def test_output_holds_no_text_and_the_db_is_untouched(box):
    before = pathlib.Path(box).read_bytes()
    out = subprocess.run([sys.executable, str(SCRIPT), "--db", box], capture_output=True, text=True, check=True).stdout
    json.loads(out)
    for frag in ("houseguest", "verdict", "kitchen", "hidden plan", "s1", "a0", "u1"):
        assert frag not in out
    # ORW-1032 (Coordinator): the output names no phrase, only counts and ids: every key is a fixed id, never tic vocabulary
    for frag in ("flat", "eyebrow", "arms", "beat", "jaw", "shrug", "look"):
        assert frag not in out.lower()
    assert sorted(json.loads(out)["tics"]) == [f"T{i}" for i in range(1, 9)]
    assert pathlib.Path(box).read_bytes() == before


def test_it_refuses_a_settings_file(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text("{}")
    with pytest.raises(SystemExit):
        rt.report(str(p))
