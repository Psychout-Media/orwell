"""ORW-1249 dev season readout: the one check's results by rule reach the turn's ledger row, and the ONE accuracy report counts them, gives the first-word p50/p95 over
the season's own window, samples rows by id only, and reads a long season in blocks (the ledger keeps 200 rows per user). Roles only; owners are invented probes."""
import asyncio
import json
import subprocess
import sys
from pathlib import Path

from src import one_check, one_check_turn, orwell_accuracy_report as R, orwell_sync_ledger as L

FE = Path(__file__).resolve().parents[1]


def _row(ts, counters=None, turn="t", session="s1"):
    return {"ts": ts, "turnId": f"{turn}{ts}", "session": session, "counters": counters or {}}


def test_the_first_checks_results_by_rule_become_counters(monkeypatch):
    got = {}
    monkeypatch.setattr(L, "note_counter", lambda user, name, n=1: got.__setitem__(name, got.get(name, 0) + n))
    f = lambda rule: one_check.Finding(rule, "outcome", (0, 1), 1, "x", {}, (), "c", "count", 0)
    res = one_check.CheckResult("pass", (f("rule-b"),), (f("rule-a"), f("rule-a")), (), ("rule-a", "rule-b"))
    one_check_turn._note_rule_counts("probe-owner", res)
    assert got == {"one-check-counted:rule-a": 2, "one-check-found:rule-b": 1}


def test_check_turn_records_them(monkeypatch):
    got = {}
    monkeypatch.setattr(L, "note_counter", lambda user, name, n=1: got.__setitem__(name, got.get(name, 0) + n))
    one_check.reset_registry()
    try:
        one_check.register_rule("probe-rule", "outcome", lambda t, s, c: [one_check.Hit(1, (0, 4), "Text")], mode=one_check.MODE_COUNT)
        monkeypatch.setattr("src.one_check_rules.register_all", lambda: None)

        async def rw(m):
            return ""
        asyncio.run(one_check_turn.check_turn("probe-owner", "Text here.", messages=[], rewrite=rw, reader=lambda o: {"phase": "veto", "beatSeq": 1}))
    finally:
        one_check.reset_registry()
    assert got.get("one-check-counted:probe-rule") == 1


def test_the_report_counts_rules_samples_ids_and_windows_the_first_word(tmp_path):
    t = 1_800_000_000_000
    rows = [_row(t, {"one-check-counted:fact-judge": 2, "reply-redo": 1}), _row(t + 1000, {}), _row(t + 2000, {"one-check-found:presence-wall": 1, "one-check-pause": 1})]
    ttfw = tmp_path / "ttfw.jsonl"
    lines = [{"ts": t / 1000 + i, "ttfw_ms": 1000 * (i + 1)} for i in range(3)] + [{"ts": t / 1000 + 99999, "ttfw_ms": 999999}]
    ttfw.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    r = R.report_from_rows(rows, "s1", str(ttfw))
    assert r["oneCheckCountedByRule"] == {"fact-judge": 2} and r["oneCheckFoundByRule"] == {"presence-wall": 1}
    assert r["oneCheckTurnsWithResults"] == 2 and r["oneCheckPauseTurns"] == 1 and r["redoTurns"] == 1
    assert [s["turnId"] for s in r["oneCheckSamples"]] == [f"t{t}", f"t{t + 2000}"]
    assert (r["ttfwSeasonN"], r["ttfwSeasonP50Ms"], r["ttfwSeasonP95Ms"]) == (3, 2000, 3000)  # the stray line outside the season is left out


def test_a_long_season_is_read_in_blocks_and_merged_without_double_counting(tmp_path):
    t = 1_800_000_000_000
    data1 = {"probe-owner": [_row(t + i, {"one-check-counted:r": 1}) for i in range(3)]}
    data2 = {"probe-owner": [_row(t + i, {"one-check-counted:r": 1}) for i in range(2, 5)]}  # overlaps one row
    b1, b2 = R.rows_since(data1, 0), R.rows_since(data2, t + 1)
    assert len(b1) == 3 and len(b2) == 3
    (_u, _s, rep), = R.merge_blocks([b1, b2])
    assert rep["turns"] == 5 and rep["oneCheckCountedByRule"] == {"r": 5}


def test_the_cli_prints_blocks_json_and_merges(tmp_path):
    t = 1_800_000_000_000
    led = tmp_path / "ledger.json"
    led.write_text(json.dumps({"probe-owner": [_row(t, {"one-check-counted:r": 1})]}))
    mod = str(FE / "src" / "orwell_accuracy_report.py")
    block = subprocess.run([sys.executable, "-I", mod, str(led), "--rows-since", "0"], capture_output=True, text=True, check=True).stdout
    (tmp_path / "b1.json").write_text(block)
    out = json.loads(subprocess.run([sys.executable, "-I", mod, "--merge", str(tmp_path / "b1.json")], capture_output=True, text=True, check=True).stdout)
    assert out[0]["report"]["oneCheckCountedByRule"] == {"r": 1}
    js = json.loads(subprocess.run([sys.executable, "-I", mod, str(led), "--json"], capture_output=True, text=True, check=True).stdout)
    assert js[0]["report"]["turns"] == 1
