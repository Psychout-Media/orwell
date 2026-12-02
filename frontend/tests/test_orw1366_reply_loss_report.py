"""ORW-1366: the nightly reply-loss report is read-only, prints aggregates only, and counts what it should, on a synthetic box (invented lines, roles only)."""
import importlib.util
import json
import os
import pathlib
import sqlite3
import subprocess
import sys

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "reply_loss_report.py"
spec = importlib.util.spec_from_file_location("reply_loss_report", SCRIPT)
rl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rl)

T0 = 1_764_590_000_000  # ms


def _iso(ms):
    import datetime as dt
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).replace(tzinfo=None).isoformat(sep=" ")


SECRET_LINE = "The houseguest whispers a plan about the veto by the pool."


@pytest.fixture
def box(tmp_path):
    db = tmp_path / "app.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, owner TEXT)")
    con.execute("CREATE TABLE chat_messages (id TEXT, session_id TEXT, role TEXT, content TEXT, metadata TEXT, timestamp TEXT, seq INTEGER)")
    con.execute("INSERT INTO sessions VALUES ('s1', 'u1')")
    rows = [
        # turn 1: nothing lost, rounds agree
        ("m1", "user", "hello", None, T0, 1),
        ("m2", "assistant", "A quiet kitchen. Someone pours coffee.", json.dumps({"round_texts": ["A quiet kitchen. Someone pours coffee."]}), T0 + 5_000, 2),
        # turn 2: one sentence lost, and a ledger line covers it
        ("m3", "user", "go on", None, T0 + 60_000, 3),
        ("m4", "assistant", "The yard is loud.", json.dumps({"round_texts": ["The yard is loud."]}), T0 + 65_000, 4),
        # turn 3: one sentence lost, nothing accounts for it, and the stored and reloaded texts disagree
        ("m5", "user", "and then", None, T0 + 120_000, 5),
        ("m6", "assistant", "Night falls.", json.dumps({"round_texts": ["Night falls. Lights out."]}), T0 + 125_000, 6),
    ]
    for mid, role, content, md, ms, seq in rows:
        con.execute("INSERT INTO chat_messages VALUES (?,?,?,?,?,?,?)", (mid, "s1", role, content, md, _iso(ms), seq))
    con.commit()
    con.close()
    io = tmp_path / "llm-io.jsonl"
    recs = [
        {"ts": T0 + 4_000, "callClass": "narration", "ok": True, "user": "u1", "response": {"text": "<think>plan</think>A quiet kitchen. Someone pours coffee."}},
        {"ts": T0 + 64_000, "callClass": "narration", "ok": True, "user": "u1", "response": {"text": "The yard is loud. " + SECRET_LINE}},
        {"ts": T0 + 124_000, "callClass": "narration", "ok": True, "user": "u1", "response": {"text": "Night falls. Someone slams the door twice."}},
        {"ts": T0 + 124_500, "callClass": "utility-extraction", "ok": True, "user": "u1", "response": {"text": "{\"moves\":[]}"}},
    ]
    io.write_text("\n".join(json.dumps(r) for r in recs) + "\n")
    led = tmp_path / "orwell_sync_ledger.json"
    led.write_text(json.dumps({"u1": [{"ts": T0 + 65_500, "session": "s1", "cutLedger": {"scene-breaker": [1, len(SECRET_LINE)]}}]}))
    return {"db": str(db), "llm_io": str(io), "ledger": str(led)}


def test_counts(box):
    r = rl.report(box["db"], box["llm_io"], box["ledger"])
    assert r["replies"] == 3 and r["withModelText"] == 3 and r["repliesWithRounds"] == 3
    assert r["repliesLosingText"] == 2
    assert r["charsLost"] == len(SECRET_LINE) + len("Someone slams the door twice.")
    assert r["charsCoveredByLedger"] == len(SECRET_LINE)
    assert r["charsUnexplained"] == len("Someone slams the door twice.") and r["repliesUnexplained"] == 1
    assert r["ledgerCharsByRule"] == {"scene-breaker": len(SECRET_LINE)}
    assert r["storedVsReloadMismatch"] == 1


def test_output_holds_no_text_and_the_db_is_untouched(box):
    before = pathlib.Path(box["db"]).read_bytes()
    out = subprocess.run([sys.executable, str(SCRIPT), "--db", box["db"], "--llm-io", box["llm_io"], "--ledger", box["ledger"]], capture_output=True, text=True, check=True)
    assert out.stdout.startswith("REPLYLOSS ") and out.stderr == ""
    for word in ("houseguest", "whispers", "kitchen", "coffee", "Night", "u1", "s1", "m4"):
        assert word not in out.stdout, f"{word!r} leaked into the report"
    assert pathlib.Path(box["db"]).read_bytes() == before, "the report wrote to app.db"


def test_the_db_is_opened_read_only(box):
    con = sqlite3.connect(f"file:{box['db']}?mode=ro", uri=True)
    with pytest.raises(sqlite3.OperationalError):
        con.execute("INSERT INTO sessions VALUES ('x','y')")
    con.close()
    src = SCRIPT.read_text()
    assert "mode=ro" in src and ".commit(" not in src and "open(" in src and "\"w\"" not in src and "'w'" not in src


def test_settings_and_key_files_are_refused(tmp_path):
    for name in ("settings.json", ".env", "id.key"):
        p = tmp_path / name
        p.write_text("{}")
        with pytest.raises(SystemExit):
            rl._guard_path(str(p))
