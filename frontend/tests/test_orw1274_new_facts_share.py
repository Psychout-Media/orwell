"""ORW-1274 (TC-0.15) slice 1: the season report's share of new facts a shown reply introduced that the turn recorded.

The classifier (slice 2) writes ``newfacts.jsonl`` next to the timing file; the report reads it by the season's time window, gives the share (recorded / introduced, "not measured" until a reply is
classified), puts a line in ``missed_targets`` under 95%, and saves the 20-reply sample (shown text + the turn's records) for a human check in a file of its own. The writer of what each turn recorded
(``turn-records.jsonl``) is exercised here too. Name-agnostic: roles only."""
import json
import os
import subprocess
import sys

import pytest

from src import orwell_accuracy_report as acc
from src import orwell_turn_records as trec

T0 = 1_800_000_000.0   # epoch seconds of the season's first turn


def _rows(n=3):
    return [{"session": "S1", "ts": int((T0 + i * 30) * 1000), "counters": {}} for i in range(n)]


def _line(i, facts, **extra):
    return {"ts": T0 + i * 30 + 5, "m": f"m{i}", "facts": facts, "reply": f"reply {i}", "records": extra.get("records", [])}


def _write(tmp_path, lines):
    p = tmp_path / "newfacts.jsonl"
    p.write_text("".join(json.dumps(x) + "\n" for x in lines))
    return str(tmp_path / "ttfw.jsonl")   # the report finds newfacts.jsonl beside the timing file


def _f(kind, recorded):
    return {"kind": kind, "recorded": recorded}


def test_not_measured_until_a_reply_is_classified(tmp_path):
    r = acc.report_from_rows(_rows(), "S1", str(tmp_path / "ttfw.jsonl"))
    assert r["newFactsShare"] == "not measured" and r["newFactsIntroduced"] == 0 and r["newFactsUnderGoal"] is False
    assert acc.missed_targets(r) == []
    assert "new facts recorded not measured" in acc.format_line("u", "S1", r)


def test_the_share_is_recorded_over_introduced_in_the_seasons_window(tmp_path):
    tt = _write(tmp_path, [_line(0, [_f("room-detail", True), _f("commitment", True)]), _line(1, [_f("biography", False), _f("commitment", True)]),
                           {"ts": T0 - 99999, "m": "old", "facts": [_f("biography", False)] * 9, "reply": "x", "records": []}])   # another season's line is not counted
    r = acc.report_from_rows(_rows(), "S1", tt)
    assert (r["newFactsIntroduced"], r["newFactsRecorded"], r["newFactsReplies"], r["newFactsShare"]) == (4, 3, 2, 0.75)
    assert r["newFactsUnderGoal"] is True
    assert any(m.startswith("new facts recorded: 75% of 4 introduced (target 95%)") for m in acc.missed_targets(r))
    assert "new facts recorded 75% (3 of 4, target 95%, BELOW TARGET)" in acc.format_line("u", "S1", r)


def test_at_or_above_the_target_is_not_a_miss(tmp_path):
    tt = _write(tmp_path, [_line(i, [_f("commitment", True)] * 4) for i in range(5)] + [_line(5, [_f("room-detail", False)] * 0 + [_f("room-detail", True)])])
    r = acc.report_from_rows(_rows(), "S1", tt)
    assert r["newFactsShare"] == 1.0 and not any("new facts" in m for m in acc.missed_targets(r))


def test_a_fact_of_another_kind_or_a_malformed_line_is_not_counted(tmp_path):
    p = tmp_path / "newfacts.jsonl"
    p.write_text("not json\n" + json.dumps(_line(0, [_f("stance", False), _f("sound", False), {"kind": "room-detail"}, _f("room-detail", True)])) + "\n" + json.dumps({"ts": "x"}) + "\n")
    r = acc.report_from_rows(_rows(), "S1", str(tmp_path / "ttfw.jsonl"))
    assert (r["newFactsIntroduced"], r["newFactsRecorded"]) == (1, 1)


def test_a_reply_with_no_new_fact_is_checked_but_adds_nothing(tmp_path):
    r = acc.report_from_rows(_rows(), "S1", _write(tmp_path, [_line(0, [])]))
    assert r["newFactsReplies"] == 1 and r["newFactsIntroduced"] == 0 and r["newFactsShare"] == "not measured"


def test_the_sample_is_twenty_replies_spread_across_the_season(tmp_path):
    rows = [{"session": "S1", "ts": int((T0 + i * 30) * 1000), "counters": {}} for i in range(100)]
    tt = _write(tmp_path, [_line(i, [_f("commitment", True)], records=[f"rec {i}"]) for i in range(100)])
    r = acc.report_from_rows(rows, "S1", tt)
    s = r["newFactsSample"]
    assert len(s) == acc.NEWFACTS_SAMPLE_N == 20
    assert s[0]["m"] == "m0" and s[-1]["m"] in ("m95", "m90") and [x["ts"] for x in s] == sorted(x["ts"] for x in s)
    assert s[3]["reply"] == "reply 15" and s[3]["records"] == ["rec 15"]


def test_the_sample_goes_to_a_file_of_its_own_and_the_report_stays_numbers(tmp_path):
    tt = _write(tmp_path, [_line(i, [_f("commitment", i % 2 == 0)]) for i in range(3)])
    r = acc.report_from_rows(_rows(), "S1", tt)
    out = tmp_path / "out"
    assert acc.save_season_files([("u", "S1", r)], str(out)) == 1
    rep = json.loads((out / "u-S1.json").read_text())
    assert "newFactsSample" not in rep["report"] and "reply 0" not in (out / "u-S1.json").read_text()
    assert rep["report"]["newFactsIntroduced"] == 3 and any("new facts recorded" in m for m in rep["misses"])
    samp = json.loads((out / "u-S1.newfacts-sample.json").read_text())
    assert samp["share"] == r["newFactsShare"] and len(samp["sample"]) == 3 and samp["sample"][0]["reply"] == "reply 0"


def test_no_sample_file_when_nothing_is_classified(tmp_path):
    out = tmp_path / "out"
    acc.save_season_files([("u", "S1", acc.report_from_rows(_rows(), "S1", str(tmp_path / "ttfw.jsonl")))], str(out))
    assert sorted(p.name for p in out.iterdir()) == ["u-S1.json"]


def test_the_doctors_misses_command_reports_it_and_stdlib_only(tmp_path):
    ledger = tmp_path / "ledger.json"
    ledger.write_text(json.dumps({"u": _rows()}))
    _write(tmp_path, [_line(0, [_f("commitment", False)])])
    r = subprocess.run([sys.executable, "-I", acc.__file__, str(ledger), "--misses"], capture_output=True, text=True, cwd=str(tmp_path))
    assert r.returncode == 3 and "new facts recorded: 0% of 1 introduced (target 95%)" in r.stdout, r.stdout + r.stderr


# ── the writer of what each turn recorded ───────────────────────────────────────────────────────────────────────
@pytest.fixture
def tr(tmp_path, monkeypatch):
    monkeypatch.setenv("ORWELL_TURN_RECORDS_FILE", str(tmp_path / "turn-records.jsonl"))
    monkeypatch.delenv("ORWELL_TURN_RECORDS", raising=False)
    from src import orwell_engine as oe
    oe.stash_noted_message_id("u", "msg-1")
    trec._LAST_REPLY.clear()
    return tmp_path / "turn-records.jsonl"


def test_a_reply_is_kept_once_per_message_and_each_accepted_record_beside_it(tr):
    trec.note_reply("u", "The reply, shown.")
    trec.note_reply("u", "The reply, shown.")
    trec.note_record("u", "room-detail", "a cracked mug on the shelf")
    trec.note_record("u", "commitment", "the player promised to wait")
    trec.note_record("u", "stance", "ignored: not a kind the recorders write")
    ev = trec.read()
    assert [(e["t"], e.get("kind")) for e in ev] == [("reply", None), ("rec", "room-detail"), ("rec", "commitment")]
    assert {e["m"] for e in ev} == {"msg-1"}
    assert ev[0]["text"] == "The reply, shown."


def test_it_is_bounded_and_can_be_turned_off(tr, monkeypatch):
    monkeypatch.setattr(trec, "MAX_BYTES", 200)
    for i in range(20):
        trec.note_record("u", "room-detail", f"detail number {i} " + "x" * 40)
    assert os.path.exists(str(tr) + ".1") and tr.stat().st_size < 600
    monkeypatch.setenv("ORWELL_TURN_RECORDS", "0")
    before = tr.read_text()
    trec.note_record("u", "room-detail", "off")
    assert tr.read_text() == before


def test_no_message_id_no_record(tr):
    from src import orwell_engine as oe
    oe._NOTED_MESSAGE_ID.pop("u2", None)
    trec.note_record("u2", "room-detail", "nobody named this turn")
    assert trec.read() == []


def test_the_three_recorders_and_the_loop_feed_it():
    here = os.path.dirname(os.path.dirname(__file__))
    def src(n):
        return open(os.path.join(here, "src", n), encoding="utf-8").read()
    assert 'orwell_turn_records.note_record(owner, "room-detail"' in src("orwell_room_canon.py")
    assert 'orwell_turn_records.note_record(owner, "commitment"' in src("orwell_open_ledger.py")
    assert 'orwell_turn_records.note_record(owner, "biography"' in src("orwell_texture.py")
    assert "_trec.note_reply(owner, _turn_narration_visible)" in src("agent_loop.py")
