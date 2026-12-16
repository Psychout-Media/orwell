"""The L3 season read (l3_read.py): offline, no rig, no model. A generated season in the ledger's own row shape is read to one report; a healthy season passes every measured gate, and each planted fault turns exactly its gate FAIL.
Run: python3 -m pytest scripts/live-run/test_l3_read.py"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import l3_read as l3  # noqa: E402


def season(tmp, n=150, fault=None, extractors=("deal", "promise")):
    rows = []
    for i in range(n):
        c = {"shadow-turns": 1, "one-check-ran": 1, "exits-handed": 1, "arrivals-handed": 1, "reading-calls": 1, "reading-ms": 900 + i}
        b = {}
        if fault == "shadow" and i < 5:
            c["shadow-would:" + extractors[0]] = 1
        if fault == "cut" and i == 3:
            c["x"] = 1
            rows.append({"ts": 1_000_000 + i, "session": "s", "sentencesCut": 2, "counters": c, "beltsFired": b})
            continue
        if fault == "overseer" and i == 9:
            c["overseer-would:advance"] = 1
        if fault == "presence" and i % 5 == 0:
            b["presence-wall"] = 1
        if fault == "forced" and i == 7:
            b["forced-advance"] = 1
        rows.append({"ts": 1_000_000 + i, "session": "s", "sentencesCut": 0, "counters": c, "beltsFired": b})
    fe = tmp / "fe"
    fe.mkdir(exist_ok=True)
    (fe / "orwell_sync_ledger.json").write_text(json.dumps({"user": rows}))
    return fe


def run(tmp, fe, cards=None):
    out = tmp / "out"
    argv = ["--fe-data", str(fe), "--out", str(out)] + (["--cards", str(cards)] if cards else [])
    rc = l3.main(argv)
    return rc, json.loads((out / "l3-report.json").read_text()) if (out / "l3-report.json").exists() else None, out


def status(rep, card, gate_part=""):
    return [g["status"] for g in rep["gates"] if g["card"] == card and gate_part in g["gate"]]


def test_a_healthy_season_passes_every_measured_gate(tmp_path):
    rc, rep, out = run(tmp_path, season(tmp_path))
    assert rc == 0 and rep["failed"] == [] and rep["turns"] == 150
    assert status(rep, "ORW-1306") == ["pass", "pass"] and status(rep, "ORW-1310") == ["pass"] and status(rep, "ORW-1288") == ["pass", "pass"]


def test_each_planted_fault_fails_its_own_gate(tmp_path):
    for fault, card, part in (("shadow", "ORW-1299", "shadow miss"), ("cut", "ORW-1306", "sentences"), ("overseer", "ORW-1310", ""), ("presence", "ORW-1288", "presence-wall"), ("forced", "ORW-1297", "")):
        d = tmp_path / fault
        d.mkdir()
        rc, rep, _ = run(d, season(d, fault=fault))
        assert rc == 1, fault
        assert "FAIL" in status(rep, card, part), fault


def test_too_few_turns_for_a_one_percent_gate_is_a_fail_not_a_pass(tmp_path):
    rc, rep, _ = run(tmp_path, season(tmp_path, n=60))
    assert "FAIL" in status(rep, "ORW-1299", "read turns")


def test_unmeasurable_gates_say_so_and_cards_without_a_number_are_hand_checks(tmp_path):
    cards = tmp_path / "cards.md"
    cards.write_text("- ORW-22: each stop kind shown\n- ORW-1306: stitch gate\nnot a card line\n")
    rc, rep, out = run(tmp_path, season(tmp_path), cards)
    assert [h["card"] for h in rep["handChecks"]] == ["ORW-22"]
    assert status(rep, "ORW-555") == ["n/a"] and status(rep, "ORW-1535") == ["n/a"]
    assert "Hand checks" in (out / "l3-report.md").read_text()


def test_no_ledger_is_could_not_run_not_a_pass(tmp_path):
    (tmp_path / "fe").mkdir()
    assert l3.main(["--fe-data", str(tmp_path / "fe"), "--out", str(tmp_path / "o")]) == 2


def test_token_curve_and_cache_from_the_model_call_archive(tmp_path):
    p = tmp_path / "io.jsonl"
    p.write_text("\n".join(json.dumps({"usage": {"input_tokens": 1000 + (i // 10) * 5, "prompt_tokens_details": {"cached_tokens": 950}}}) for i in range(120)))
    g = {x["card"]: x for x in l3.llm_io_gates(str(p))}
    assert g["ORW-555"]["status"] == "pass" and g["ORW-1491"]["status"] == "pass"
    p.write_text("\n".join(json.dumps({"usage": {"input_tokens": 1000 + i * 40}}) for i in range(120)))
    assert {x["card"]: x for x in l3.llm_io_gates(str(p))}["ORW-1491"]["status"] == "FAIL"


def test_the_report_carries_no_text_fields(tmp_path):
    rc, rep, out = run(tmp_path, season(tmp_path))
    blob = (out / "l3-report.json").read_text()
    assert '"content"' not in blob and '"text"' not in blob.replace('"handChecks"', "")


def test_what_fired_markers_are_read_by_name_from_both_shapes(tmp_path):
    summary = {"eventTypes": [{"type": "feud-recur", "perSeason": 60.1, "seasons": 8}, {"type": "talk-break-in", "perSeason": 2.5, "seasons": 3}], "milestones": [], "houseLifeActions": []}
    season = {"eventTypes": {"feud-recur": 64, "feud-blowup": 14}}
    for name, data in (("summary", summary), ("season", season)):
        f = tmp_path / (name + ".json")
        f.write_text(json.dumps(data))
        g = {(x["card"], x["gate"]): x["value"] for x in l3.what_fired_gates(str(f))}
        assert g[("ORW-1611", "a feud back on its sore point")].startswith(("60.1", "64"))
    assert g[("ORW-1535", "break-ins on a private word")].startswith("0 fired")
    assert l3.what_fired_gates(str(tmp_path / "summary.json"))[0]["value"].startswith("2.5")


def _turns(tmp, with_touch=True, ignored=False):
    rows = [{"label": "w1-1", "text": "Quiet in the kitchen.", "settled": True}]
    rows.append({"label": "w1-2", "probe": "orw900-flirt", "sent": "I flirt a little.", "text": "A warm laugh and a smile.", "settled": True})
    if with_touch:
        rows.append({"label": "w1-3", "probe": "orw900-touch", "sent": "I rest my hand on their arm.", "text": "They changed the subject." if ignored else "They lean into it.", "settled": True})
    p = tmp / "turns.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows))
    return p


def test_the_touch_reply_is_written_for_the_read_and_never_into_the_json_report(tmp_path):
    fe = season(tmp_path)
    out = tmp_path / "out"
    rc = l3.main(["--fe-data", str(fe), "--turns", str(_turns(tmp_path, ignored=True)), "--out", str(out)])
    rep = json.loads((out / "l3-report.json").read_text())
    md = (out / "touch-read.md").read_text()
    assert "They changed the subject." in md and "I rest my hand on their arm." in md and "A warm laugh" in md
    assert "They changed the subject." not in json.dumps(rep) and rep["touchProbe"] == {"played": True}
    assert any(h["card"] == "ORW-900" for h in rep["handChecks"]) and "touch-read.md" in (out / "l3-report.md").read_text()


def test_a_season_that_never_played_the_touch_says_so(tmp_path):
    fe = season(tmp_path)
    out = tmp_path / "out"
    l3.main(["--fe-data", str(fe), "--turns", str(_turns(tmp_path, with_touch=False)), "--out", str(out)])
    rep = json.loads((out / "l3-report.json").read_text())
    assert rep["touchProbe"] == {"played": False} and "never played" in (out / "touch-read.md").read_text()
    assert any("never played" in h["text"] for h in rep["handChecks"])
