"""ORW-1276 (TC-0.17): the turn's timing line carries the time from the message to the whole reply handed to the client, and the season report shows its median and p90. Invented ids only."""
import importlib
import json

tt = importlib.import_module("src.orwell_ttfw")
ar = importlib.import_module("src.orwell_accuracy_report")


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def test_the_turn_line_carries_first_word_and_whole_reply_ms(tmp_path, monkeypatch):
    monkeypatch.setenv("ORWELL_TTFW_FILE", str(tmp_path / "ttfw.jsonl"))
    clk = Clock()
    rec, tok = tt.begin_turn("s1", clk)
    clk.t += 1.5
    rec.first_word()
    clk.t += 3.0          # the narrator finishes 3 s later; the check passes at once
    line = tt.end_turn(rec, tok)
    assert line["ttfw_ms"] == 1500 and line["whole_ms"] == 4500
    assert json.loads((tmp_path / "ttfw.jsonl").read_text().splitlines()[-1])["whole_ms"] == 4500


def test_the_season_report_shows_the_whole_reply_median_and_p90(tmp_path):
    f = tmp_path / "ttfw.jsonl"
    f.write_text("".join(json.dumps({"ts": 1000.0 + i, "sid": "x", "ttfw_ms": 500, "whole_ms": 1000 * (i + 1)}) + "\n" for i in range(10)))
    w = ar.ttfw_percentiles(str(f), 900, 1100, field="whole_ms")
    assert w["n"] == 10 and w["p50"] == 6000 and w["p90"] == 10000
    row = {"session": "s1", "turnId": "t", "ts": 1005000}
    r = ar.report_from_rows([row], "s1", str(f))
    assert r["wholeReplySeasonP50Ms"] is not None and r["wholeReplySeasonN"] >= 1
    assert "whole reply p50" in ar.format_line("p", "s1", r)


def test_a_line_without_whole_ms_is_skipped_not_counted(tmp_path):
    f = tmp_path / "ttfw.jsonl"
    f.write_text(json.dumps({"ts": 1000.0, "sid": "x", "ttfw_ms": 500}) + "\n")
    assert ar.ttfw_percentiles(str(f), 900, 1100, field="whole_ms") == {}
