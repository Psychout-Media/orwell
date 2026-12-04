"""ORW-1366: the delivery replay runs recorded narrator text through current main's stages, prints counts only, writes nothing, and labels what it cannot replay.
Synthetic box: invented lines, roles only."""
import datetime as dt
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys

import pytest

FRONTEND = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = FRONTEND / "scripts" / "reply_replay.py"
T0 = 1_764_590_000_000
PLAIN = "The houseguest waters the plants by the pool."
LEAK = "Let me record that interaction with the tool now."
SECRET = "A nominee whispers about the veto in the storage room."


def _iso(ms):
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).replace(tzinfo=None).isoformat(sep=" ")


@pytest.fixture
def box(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    con = sqlite3.connect(d / "app.db")
    con.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, owner TEXT)")
    con.execute("CREATE TABLE chat_messages (id TEXT, session_id TEXT, role TEXT, content TEXT, metadata TEXT, timestamp TEXT, seq INTEGER)")
    con.execute("INSERT INTO sessions VALUES ('s1', 'u1')")
    rows = [
        ("m1", "user", "hello", T0, 1),
        # stored then: the plain sentence was cut by something (a board rule) that this replay does not run; it keeps it
        ("m2", "assistant", "The kitchen is quiet. " + SECRET, T0 + 5_000, 2),
        ("m3", "user", "go on", T0 + 60_000, 3),
        # stored then: the leak was cut then too
        ("m4", "assistant", "The yard is loud.", T0 + 65_000, 4),
    ]
    for mid, role, content, ms, seq in rows:
        con.execute("INSERT INTO chat_messages VALUES (?,?,?,?,?,?,?)", (mid, "s1", role, content, None, _iso(ms), seq))
    con.commit()
    con.close()
    recs = [
        {"ts": T0 + 4_000, "callClass": "narration", "ok": True, "user": "u1", "response": {"text": "<think>plan</think>The kitchen is quiet. " + PLAIN + " " + SECRET}},
        {"ts": T0 + 64_000, "callClass": "narration", "ok": True, "user": "u1", "response": {"text": "The yard is loud. " + LEAK}},
    ]
    (d / "llm-io.jsonl").write_text("\n".join(json.dumps(r) for r in recs) + "\n")
    (d / "settings.json").write_text(json.dumps({"game_one_check": True}))
    return d


def _snapshot(d):
    return {p.name: (p.stat().st_mtime_ns, p.stat().st_size) for p in d.iterdir()}


def _run(*args, cwd):
    p = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, cwd=cwd, timeout=300)
    assert p.returncode == 0, p.stderr[-2000:]
    return p


def test_replay_counts_by_stage_and_labels_what_it_cannot_replay(box, tmp_path):
    before = _snapshot(box)
    p = _run("--llm-io", str(box / "llm-io.jsonl"), "--db", str(box / "app.db"), cwd=tmp_path)
    lines = p.stdout.strip().splitlines()
    assert len(lines) == 1 and lines[0].startswith("REPLYREPLAY ")
    out = json.loads(lines[0][len("REPLYREPLAY "):])
    assert out["replies"] == 2 and out["narratorCalls"] == 2
    st = out["stages"]["stream"]
    # the leak is cut on main's stream path, and the cut ledger names its rule: nothing unexplained
    assert st["replies"] == 1 and st["charsLost"] >= len(LEAK) - 2
    assert st["ledgerCharsByRule"].get("leak-scrub", 0) >= st["charsLost"] and st["charsUnexplained"] == 0
    for stage in ("save", "reload"):
        assert out["stages"][stage]["charsLost"] == 0
    bt = out["buildThen"]
    # lost then: the plain sentence (reply 1) and the leak (reply 2); main's replay keeps the plain sentence, so it is labelled not replayable, never fixed
    assert bt["repliesLosingText"] == 2
    assert bt["boardRulesOrOneCheckNotReplayable"] == len(PLAIN) and bt["repliesNotReplayable"] == 1
    assert "fixed" not in bt["label"].replace("never 'fixed'", "")
    assert "outcome-guard" in out["notReplayed"] and "one-check" in out["notReplayed"]
    # it read the box and wrote nothing into it
    assert _snapshot(box) == before


def test_nothing_lands_in_the_working_directory(box, tmp_path):
    """The app's ORM database defaults to a RELATIVE ./data/app.db: run from the box's frontend directory, an unguarded import would open the live one. The replay points it, the data
    directory and the working directory at a scratch directory, and removes that."""
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    _run("--llm-io", str(box / "llm-io.jsonl"), "--db", str(box / "app.db"), cwd=cwd)
    assert list(cwd.iterdir()) == []


def test_output_carries_no_text(box, tmp_path):
    p = _run("--llm-io", str(box / "llm-io.jsonl"), "--db", str(box / "app.db"), cwd=tmp_path)
    blob = p.stdout + p.stderr
    for line in (PLAIN, LEAK, SECRET, "kitchen", "yard", "plan", "hello", "s1", "u1"):
        assert line not in blob


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_render_stage_runs_markdown_js_headless(box, tmp_path):
    p = _run("--llm-io", str(box / "llm-io.jsonl"), cwd=tmp_path)
    out = json.loads(p.stdout.split("REPLYREPLAY ", 1)[1])
    assert out["renderRan"] is True and out["stages"]["render"]["charsLost"] == 0


def test_no_render_flag_and_trace_only(box, tmp_path):
    p = _run("--llm-io", str(box / "llm-io.jsonl"), "--no-render", cwd=tmp_path)
    out = json.loads(p.stdout.split("REPLYREPLAY ", 1)[1])
    assert out["renderRan"] is False and "buildThen" not in out and out["replies"] == 2


def test_refuses_settings_and_key_files(tmp_path):
    p = subprocess.run([sys.executable, str(SCRIPT), "--llm-io", str(tmp_path / "settings.json")], capture_output=True, text=True, cwd=tmp_path)
    assert p.returncode != 0 and "refused" in p.stderr


def test_every_split_rejoins_to_the_text():
    sys.path.insert(0, str(FRONTEND / "scripts"))
    import importlib
    rr = importlib.import_module("reply_replay")
    text = "One two. Three four five."
    for how in rr.SPLITS:
        assert "".join(rr.split(text, how)) == text


# ORW-1366 render: the stored text is markdown and the rendered text is not. Two replies whose kept sentences carry emphasis
# were counted as "lost on main, kept then" (lostOnMainReplayNotThen) though every word reached the screen.
EMPH = "A nominee *whispers* to the **veto holder** by the pool."


@pytest.fixture
def emphasis_box(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    con = sqlite3.connect(d / "app.db")
    con.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, owner TEXT)")
    con.execute("CREATE TABLE chat_messages (id TEXT, session_id TEXT, role TEXT, content TEXT, metadata TEXT, timestamp TEXT, seq INTEGER)")
    con.execute("INSERT INTO sessions VALUES ('s1', 'u1')")
    rows = [("m1", "user", "hello", T0, 1), ("m2", "assistant", PLAIN + " " + EMPH, T0 + 5_000, 2),
            ("m3", "user", "go on", T0 + 60_000, 3), ("m4", "assistant", "The yard is _loud_. " + EMPH, T0 + 65_000, 4)]
    for mid, role, content, ms, seq in rows:
        con.execute("INSERT INTO chat_messages VALUES (?,?,?,?,?,?,?)", (mid, "s1", role, content, None, _iso(ms), seq))
    con.commit()
    con.close()
    recs = [{"ts": T0 + 4_000, "callClass": "narration", "ok": True, "user": "u1", "response": {"text": PLAIN + " " + EMPH}},
            {"ts": T0 + 64_000, "callClass": "narration", "ok": True, "user": "u1", "response": {"text": "The yard is _loud_. " + EMPH}}]
    (d / "llm-io.jsonl").write_text("\n".join(json.dumps(r) for r in recs) + "\n")
    return d


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_markdown_emphasis_is_not_a_render_loss(emphasis_box, tmp_path):
    p = _run("--llm-io", str(emphasis_box / "llm-io.jsonl"), "--db", str(emphasis_box / "app.db"), cwd=tmp_path)
    out = json.loads(p.stdout.split("REPLYREPLAY ", 1)[1])
    assert out["renderRan"] is True and out["replies"] == 2
    render = out["stages"]["render"]
    assert render["charsLost"] == 0 and out["endToEnd"]["charsLost"] == 0
    # the two replies' emphasised sentences are counted apart, as markup only
    assert render["markupOnlyChars"] >= 2 * len(EMPH)
    bt = out["buildThen"]
    assert bt["lostOnMainReplayNotThen"] == 0 and bt["repliesLostOnMainReplayNotThen"] == 0 and bt["repliesLosingText"] == 0


def test_a_real_render_drop_still_counts():
    sys.path.insert(0, str(FRONTEND / "scripts"))
    import importlib
    rr = importlib.import_module("reply_replay")
    rl = rr._load_report_helpers()
    stored = PLAIN + " " + EMPH
    assert rr.lost_rendered(rl, [stored], PLAIN + " A nominee whispers to the veto holder by the pool .") == (0, len(EMPH))
    lost, markup = rr.lost_rendered(rl, [stored], "A nominee whispers to the veto holder by the pool.")
    assert lost == len(PLAIN) and markup == len(EMPH)
