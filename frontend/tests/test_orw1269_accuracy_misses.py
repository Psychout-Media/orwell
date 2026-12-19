"""ORW-1269 (TC-0.10): the accuracy report names the contract measures a season misses, and the doctor turns each into a degraded reason. Invented ids only; numbers, never text."""
import importlib
import json
import re
import subprocess
import sys
from pathlib import Path

ar = importlib.import_module("src.orwell_accuracy_report")
MOD = Path(ar.__file__)
DOCTOR = (Path(__file__).resolve().parents[2] / "deploy" / "orwell-doctor.sh").read_text(encoding="utf-8")


def _row(**kw):
    base = {"session": "s1", "turnId": "t", "sentencesCut": 0, "desyncDetected": False, "redo": False}
    base.update(kw)
    return base


def _report(rows):
    return ar.report_from_rows(rows, "s1")


def test_a_clean_season_misses_nothing():
    assert ar.missed_targets(_report([_row() for _ in range(5)])) == []


def test_a_deleted_sentence_and_an_out_of_sync_turn_are_named_with_their_counts():
    r = _report([_row(sentencesCut=2), _row(desyncDetected=True), _row()])
    names = ar.missed_targets(r)
    assert any(n.startswith("sentences deleted from a shown reply: 2") for n in names)
    assert any(n.startswith("turns flagged out of sync: 1") for n in names)


def test_replies_written_twice_miss_at_five_percent_and_not_below():
    ok = _report([_row() for _ in range(40)])
    assert ar.missed_targets(ok) == []
    r = dict(ok, redoRate=0.05, redoTurns=2)
    assert any("replies written twice" in n for n in ar.missed_targets(r))
    assert not any("replies written twice" in n for n in ar.missed_targets(dict(ok, redoRate=0.049)))


def test_a_measure_with_nothing_to_measure_is_not_a_miss():
    r = dict(_report([_row()]), voicedRate="not measured", voicedUnderGoal=False, midTalkVoicedRate=None, redoRate=None)
    assert ar.missed_targets(r) == []


def test_time_to_first_word_misses_above_fifteen_seconds_and_not_at_it():
    """ORW-1252, retargeted ORW-1306 (owner record): the season's median time to first word, which under the hold is the checked reply's delivery, no worse than 15 s."""
    ok = _report([_row()])
    assert ar.TTFW_MAX_MS == 15000
    assert ar.missed_targets(dict(ok, ttfwSeasonP50Ms=15000, ttfwSeasonN=40)) == []
    assert ar.missed_targets(dict(ok, ttfwSeasonP50Ms=9400, ttfwSeasonN=40)) == [], "9.4 s is inside the accepted 10 to 15 s for a held, checked reply"
    names = ar.missed_targets(dict(ok, ttfwSeasonP50Ms=16400, ttfwSeasonN=40))
    assert names == ["time to first word: 16.4s median over 40 turns (target 15s or less)"]
    assert ar.missed_targets(dict(ok, ttfwSeasonP50Ms=None, ttfwSeasonN=0)) == [], "no timing lines is nothing to measure, not a miss"


def test_mid_talk_departures_miss_below_one_hundred_percent():
    r = dict(_report([_row()]), midTalkVoicedRate=0.5)
    assert any(n.startswith("mid-talk departures voiced: 50%") for n in ar.missed_targets(r))


def test_the_cli_exits_3_naming_the_season_and_0_when_clean(tmp_path):
    led = tmp_path / "ledger.json"
    led.write_text(json.dumps({"p": [_row(sentencesCut=1)]}))
    p = subprocess.run([sys.executable, "-I", str(MOD), str(led), "--misses"], capture_output=True, text=True)
    assert p.returncode == 3 and p.stdout.startswith("MISS p season s1:") and "sentences deleted" in p.stdout
    led.write_text(json.dumps({"p": [_row()]}))
    p = subprocess.run([sys.executable, "-I", str(MOD), str(led), "--misses"], capture_output=True, text=True)
    assert p.returncode == 0 and p.stdout == ""


def test_the_doctor_makes_each_miss_a_degraded_reason_not_a_failing_check():
    block = DOCTOR[DOCTOR.index("accuracy_report_check()"):DOCTOR.index("disk_space_check()")]
    assert "--misses" in block and re.search(r"DEGRADED_REASONS\+=\(\"accuracy: ", block)
    assert "fails=$((fails" not in block and "SEASON_HOLD_FAILS" not in block  # a restart cannot cure it: no bounce, no failing check


def test_save_writes_one_file_per_season_with_its_misses(tmp_path):
    led = tmp_path / "ledger.json"
    led.write_text(json.dumps({"p": [_row(session="s1", sentencesCut=1), _row(session="s2")]}))
    out = tmp_path / "accuracy"
    p = subprocess.run([sys.executable, "-I", str(MOD), str(led), "--save", str(out)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert sorted(f.name for f in out.iterdir()) == ["p-s1.json", "p-s2.json"]  # no half-written temp file is left behind
    s1 = json.loads((out / "p-s1.json").read_text())
    assert s1["season"] == "s1" and s1["report"]["sentencesCut"] == 1 and s1["misses"]
    assert json.loads((out / "p-s2.json").read_text())["misses"] == []


def test_the_cut_ledger_never_changes_the_turn_count():
    r = _report([_row(cutLedger={"a-rule": {"cuts": 7, "chars": 90}})] + [_row() for _ in range(3)])
    assert r["turns"] == 4 and r["cutLedgerByRule"]
