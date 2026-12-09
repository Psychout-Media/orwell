"""The post-playtest readout (tools/playtest_readout.py): aggregates from the ledger, the timing file and the journal, and nothing that names anyone or quotes a message.
Also the judges' ledger counters it reads. Synthetic data only; roles only."""
import asyncio
import json
import pathlib
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = REPO / "tools" / "playtest_readout.py"


def _data(tmp_path):
    row = {"ts": 1_000_000_000, "turnId": "turn-secret-id", "session": "season-secret-id", "sentencesCut": 2, "cutsByGuard": {"presence-wall": 2}, "desyncDetected": True,
           "note": "words a player typed",
           "counters": {"reading-calls": 1, "reading-turns-read": 1, "reading-ms": 900, "reading-missed:auto-confide": 1, "one-check-ran": 1, "contradiction-shown": 1,
                        "fact-judge-turns": 2, "fact-judge-timeout": 1, "exits-handed": 4, "exits-unvoiced": 1, "one-check-found:fact-judge": 1}}
    old = dict(row, ts=1, counters={"reading-calls": 50})
    (tmp_path / "orwell_sync_ledger.json").write_text(json.dumps({"player-secret-name": [old, row], "other-player": [dict(row, counters={"reading-calls": 1, "reading-fallback": 1})]}))
    (tmp_path / "ttfw.jsonl").write_text("\n".join(json.dumps({"ts": 1_000_000 + i, "sid": "abc", "ttfw_ms": 100 * i, "whole_ms": 200 * i}) for i in range(1, 11)) + "\nnot json\n")
    (tmp_path / "journal.txt").write_text(
        "x [one-check] findings=1 rules=fact-judge rewrite=1 result=rewritten check_ms=1200 rewrite_ms=2300\n"
        "x [one-check] findings=0 rules=- rewrite=0 result=pass check_ms=800 rewrite_ms=0\n"
        "x [reading] outcome=read kinds=['move'] ms=900 user=player-secret-name\n"
        "x [reading] outcome=fallback:timeout kinds=['talk'] ms=6000 user=player-secret-name\n"
        "x a line that quotes words a player typed\n")


def test_the_readout_gives_aggregates_and_names_nobody(tmp_path):
    _data(tmp_path)
    run = subprocess.run([sys.executable, "-I", str(SCRIPT), "--data-dir", str(tmp_path), "--since", "999000", "--until", "1001000", "--journal", str(tmp_path / "journal.txt")],
                         capture_output=True, text=True, check=True)
    out = json.loads(run.stdout)
    assert out["turns"] == 2, "the row before the window is left out"
    assert out["reading"]["readingCalls"] == 2 and out["reading"]["readingFallbacks"] == 1 and out["reading"]["missedByOldExtractor (ORW-1299)"] == {"auto-confide": 1}
    assert out["contradictions (ORW-1270)"] == {"repliesChecked": 1, "contradictionsShown": 1}
    assert out["cuts (ORW-1271)"]["sentencesCut"] == 4 and out["outOfSync (ORW-1272)"]["desyncTurns"] == 2
    assert out["voiced (ORW-1273)"]["voicedRate"] == 0.75
    assert out["judges"]["fact-judge"] == {"turns": 2, "timeouts": 1, "errors": 0}
    assert out["latency (ORW-1536)"]["firstWordMs"] == {"n": 10, "p50": 600, "p95": 1000}
    assert out["fromJournal"]["oneCheck"]["results"] == {"rewritten": 1, "pass": 1} and out["fromJournal"]["reading"]["outcomes"] == {"read": 1, "fallback:timeout": 1}
    for private in ("player-secret-name", "other-player", "season-secret-id", "turn-secret-id", "words a player typed"):
        assert private not in run.stdout
    assert sorted(p.name for p in tmp_path.iterdir()) == ["journal.txt", "orwell_sync_ledger.json", "ttfw.jsonl"], "read-only"


def test_a_missing_ledger_says_so_and_exits_1(tmp_path):
    run = subprocess.run([sys.executable, "-I", str(SCRIPT), "--data-dir", str(tmp_path)], capture_output=True, text=True)
    assert run.returncode == 1 and "unavailable" in run.stderr


def test_the_fact_judge_counts_its_turns_and_timeouts_on_the_turn_row(monkeypatch):
    from src import orwell_sync_ledger as led
    from src.one_check_rules import fact_judge as fj
    seen: list = []
    monkeypatch.setattr(led, "note_counter", lambda owner, name, n=1: seen.append((owner, name)))
    monkeypatch.setattr(fj, "timeout_s", lambda: 0.05)

    async def slow(*a, **k):
        await asyncio.sleep(1)

    assert asyncio.run(fj.judge("The nominee leaves the room.", "sheet", owner="o", call=slow, endpoint=("u", "m", {}))) is None
    assert seen == [("o", "fact-judge-turns"), ("o", "fact-judge-timeout")]


def test_held_per_turn_and_record_numbers(tmp_path):
    counters = {"canon-recorded": 2, "canon-refused": 1, "scene-record:model": 1, "scene-record:asked": 1}
    (tmp_path / "orwell_sync_ledger.json").write_text(json.dumps({"u": [{"ts": 1_000_000_000, "turnId": f"t{i}", "counters": counters} for i in range(4)]}))
    (tmp_path / "journal.txt").write_text("x [orwell] pre-emission guard HELD a morning-light claim for user=u\nx [orwell] scene circuit-breaker HELD a phantom board change\nnothing\n")
    run = subprocess.run([sys.executable, "-I", str(SCRIPT), "--data-dir", str(tmp_path), "--since", "999000", "--until", "1001000", "--journal", str(tmp_path / "journal.txt")],
                         capture_output=True, text=True, check=True)
    out = json.loads(run.stdout)
    assert out["heldPerTurn (ORW-1021, alert above 0.02)"] == 0.5
    facts = out["newFactRecording (ORW-1274)"]
    assert facts["roomDetails (ORW-1311, class b)"] == {"recorded": 8, "refused": 4, "shareKept": 0.667}
    assert facts["socialScenes (ORW-1314, class e)"]["shareKept"] == 0.5
