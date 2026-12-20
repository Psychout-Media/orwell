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
    assert [h["card"] for h in rep["handChecks"] if h["card"] not in l3.HAND_ALSO] == ["ORW-22"]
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
    blob = json.dumps({k: v for k, v in rep.items() if k != "handChecks"})   # the hand-check lines are the cards' own text
    assert '"content"' not in blob and '"text"' not in blob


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


# ---- the owed-number gates (ORW-1561, 1590, 554, 1536, 1531, 1493, 1215, 781, 52, 1611) ----
import hashlib  # noqa: E402


def _sidof(s):
    return hashlib.sha1(s.encode()).hexdigest()[:10]


def _ttfw(tmp, waits, pre=True, toast_waits=()):
    """A timing file in the file's own shape, one line per ledger row of season(): ts in seconds, the first rows' belts decide toast turns."""
    lines = []
    for i, w in enumerate(list(toast_waits) + list(waits)):
        d = {"ts": 1000.0 + i, "sid": _sidof("s"), "ttfw_ms": 500, "whole_ms": w}
        if pre:
            d["pre_ms"] = 40
        lines.append(d)
    p = tmp / "ttfw.jsonl"
    p.write_text("\n".join(json.dumps(d) for d in lines))
    return p


def _season_with_toasts(tmp, n_toast, n=60):
    rows = []
    for i in range(n):
        b = {"premiere-arrival-pre-release": 1} if i < n_toast else {}
        rows.append({"ts": 1_000_000 + i * 1000, "session": "s", "sentencesCut": 0, "counters": {"one-check-ran": 1}, "beltsFired": b})
    fe = tmp / "fe"
    fe.mkdir(exist_ok=True)
    (fe / "orwell_sync_ledger.json").write_text(json.dumps({"user": rows}))
    return fe


def _wait(tmp, waits, toast_waits=(), pre=True, n_toast=0):
    fe = _season_with_toasts(tmp, n_toast, n=len(waits) + len(toast_waits))
    t = _ttfw(tmp, waits, pre, toast_waits)
    out = tmp / "out"
    l3.main(["--fe-data", str(fe), "--ttfw", str(t), "--out", str(out)])
    return json.loads((out / "l3-report.json").read_text())


def test_orw1561_wait_median_and_toast_turns(tmp_path):
    rep = _wait(tmp_path, [6000] * 40, toast_waits=[15000] * 6, n_toast=6)
    assert status(rep, "ORW-1561") == ["pass", "pass"]


def test_orw1561_toast_gate_is_na_under_five_matched_toast_turns(tmp_path):
    rep = _wait(tmp_path, [6000] * 40, toast_waits=[15000] * 4, n_toast=4)
    g = [x for x in rep["gates"] if x["card"] == "ORW-1561" and "toast" in x["gate"]][0]
    assert g["status"] == "n/a" and "4 MATCHED" in g["value"]


def test_orw1561_planted_slow_median_and_slow_toasts_fail(tmp_path):
    rep = _wait(tmp_path, [12000] * 40, toast_waits=[30000] * 6, n_toast=6)
    assert status(rep, "ORW-1561") == ["FAIL", "FAIL"]


def test_orw1561_old_timing_file_without_pre_ms_or_few_turns_is_not_a_pass(tmp_path):
    d = tmp_path / "a"
    d.mkdir()
    assert status(_wait(d, [6000] * 40, pre=False), "ORW-1561") == ["n/a", "n/a"]
    d = tmp_path / "b"
    d.mkdir()
    assert status(_wait(d, [6000] * 10), "ORW-1561") == ["FAIL", "n/a"]   # too few timed turns for the median: a fail, as the 1% gate floor does; no toast row: n/a


def _ledger_files(tmp, faith_hit, cond_hit, n=30, rollup_in=None):
    fe = tmp / "fe"
    fe.mkdir(exist_ok=True)
    ents = [{"callSite": "agent_loop.faith_check", "inputTokens": 1000, "cachedTokens": faith_hit, "calls": 1} for _ in range(n)]
    ents += [{"callSite": "day-condense", "inputTokens": 1000, "cachedTokens": cond_hit, "calls": 1} for _ in range(n)]
    (fe / "orwell_token_ledger.json").write_text(json.dumps({"user": ents}))
    sites = {"a|m": 100000, "b|m": 90000, "c|m": 80000, "d|m": 70000, "e|m": 60000, "f|m": 10}
    (fe / "orwell_token_ledger_rollup.json").write_text(json.dumps({"user": {"daily": {"2026-12-16": {k: {"inputTokens": v if rollup_in is None else v * rollup_in, "cacheHitTokens": v // 2} for k, v in sites.items()}}}}))
    return fe


def test_orw1590_cache_hits_pass_fail_and_na(tmp_path):
    fe = _ledger_files(tmp_path, 900, 800)
    assert [g["status"] for g in l3.token_ledger_gates(str(fe), None) if g["card"] == "ORW-1590"] == ["pass", "pass"]
    fe = _ledger_files(tmp_path, 100, 0)           # still at the 12-08 figures (10%, 0%)
    assert [g["status"] for g in l3.token_ledger_gates(str(fe), None) if g["card"] == "ORW-1590"] == ["FAIL", "FAIL"]
    empty = tmp_path / "empty"
    empty.mkdir()
    assert [g["status"] for g in l3.token_ledger_gates(str(empty), None) if g["card"] == "ORW-1590"] == ["n/a", "n/a"]


def test_orw554_top_five_sites_and_report_against_provider_counts(tmp_path):
    fe = _ledger_files(tmp_path, 900, 800)
    arch = tmp_path / "io.jsonl"
    arch.write_text("\n".join(json.dumps({"usage": {"input_tokens": 13300}}) for _ in range(30)))   # 399,000 against the roll-up's 400,010: 0.3% apart
    g = {x["gate"]: x for x in l3.token_ledger_gates(str(fe), str(arch)) if x["card"] == "ORW-554"}
    assert g["top five call sites and hit rates"]["status"] == "pass" and g["report input tokens against provider counts"]["status"] == "pass"
    arch.write_text("\n".join(json.dumps({"usage": {"input_tokens": 16000}}) for _ in range(30)))   # 480,000: 17% apart
    g = {x["gate"]: x for x in l3.token_ledger_gates(str(fe), str(arch)) if x["card"] == "ORW-554"}
    assert g["report input tokens against provider counts"]["status"] == "FAIL"
    g = {x["gate"]: x for x in l3.token_ledger_gates(str(fe), None) if x["card"] == "ORW-554"}
    assert g["report input tokens against provider counts"]["status"] == "n/a"


def _log(tmp, checks=60, rewrites=0, lag="", looks_failed=0, looks_fb=0, rewrite_result="rewritten"):
    L = []
    for i in range(checks):
        rw = i < rewrites
        L.append("INFO [one-check] findings=%d rules=a rewrite=%d result=%s check_ms=%d rewrite_ms=%d" % (1 if rw else 0, 1 if rw else 0, rewrite_result if rw else "pass", 1000 + i * 10, 2300 if rw else 0))
    L += ["WARNING [loop-lag] the event loop was blocked 368 ms (guard 250 ms); held by: %s" % lag] if lag else []
    L += ["INFO [orwell] turn line"] * 60 + ["INFO [cast-authoring] casting"]
    L += ["INFO look check failed for x"] * looks_failed + ["INFO look-fallback for y"] * looks_fb
    p = tmp / "fe.log"
    p.write_text("\n".join(L))
    return p


def _rd(tmp, log, cut=False, pause=0):
    fe = season(tmp, n=150, fault="cut" if cut else None)
    if pause:
        rows = json.loads((fe / "orwell_sync_ledger.json").read_text())["user"]
        for r in rows[:pause]:
            r["counters"]["one-check-pause"] = 1
        (fe / "orwell_sync_ledger.json").write_text(json.dumps({"user": rows}))
    out = tmp / "out"
    l3.main(["--fe-data", str(fe), "--fe-log", str(log), "--out", str(out)])
    return json.loads((out / "l3-report.json").read_text())


def test_orw1536_check_and_rewrite_ms_percentiles_are_read_from_the_log(tmp_path):
    rep = _rd(tmp_path, _log(tmp_path, rewrites=3))
    v = {g["gate"]: g["value"] for g in rep["gates"] if g["card"] == "ORW-1536"}
    assert v["check_ms p50, p95, max"].startswith("1300, 1570, 1590 ms over 60") and v["rewrite_ms p50, p95, max"].startswith("2300, 2300, 2300 ms over 3")
    assert status(rep, "ORW-1536") == ["FAIL", "n/a"]   # p95 check_ms 1570 > the 1500 bar; rewrite_ms is reported only (Coordinator ruling 12-17)
    q = tmp_path / "fast"
    q.mkdir()
    assert status(_rd(q, _log(q, checks=30, rewrites=2)), "ORW-1536") == ["pass", "n/a"]   # p95 1280 <= 1500
    d = tmp_path / "none"
    d.mkdir()
    rep = _rd(d, _log(d, checks=0))
    assert status(rep, "ORW-1536") == ["n/a"] and "no [one-check] line" in [g["value"] for g in rep["gates"] if g["card"] == "ORW-1536"][0]


def test_orw1531_rewrite_rate_whole_reply_and_pauses(tmp_path):
    rep = _rd(tmp_path, _log(tmp_path, rewrites=2))
    assert status(rep, "ORW-1531") == ["pass", "pass", "pass"]
    a = tmp_path / "a"; a.mkdir()
    assert "FAIL" in status(_rd(a, _log(a, rewrites=10)), "ORW-1531", "under 5%")              # 10 of 60 rewritten
    b = tmp_path / "b"; b.mkdir()
    assert status(_rd(b, _log(b, rewrites=2), cut=True), "ORW-1531", "whole reply") == ["FAIL"]  # a sentence cut after a played rewrite
    c = tmp_path / "c"; c.mkdir()
    assert status(_rd(c, _log(c, rewrites=0)), "ORW-1531", "whole reply") == ["n/a"]            # no rewrite played: not a pass
    d = tmp_path / "d"; d.mkdir()
    assert status(_rd(d, _log(d), pause=20), "ORW-1531", "pause") == ["FAIL"]


def test_orw1493_loop_lag_from_the_two_frames(tmp_path):
    assert status(_rd(tmp_path, _log(tmp_path, lag="other_frame")), "ORW-1493") == ["pass"]
    a = tmp_path / "a"; a.mkdir()
    assert status(_rd(a, _log(a, lag="x <- _connect_stdio")), "ORW-1493") == ["FAIL"]
    b = tmp_path / "b"; b.mkdir()
    out = b / "out"
    l3.main(["--fe-data", str(season(b)), "--out", str(out)])
    assert status(json.loads((out / "l3-report.json").read_text()), "ORW-1493") == ["n/a"]      # no log given


def test_orw1215_look_check_counts(tmp_path):
    assert status(_rd(tmp_path, _log(tmp_path, looks_failed=2, looks_fb=1)), "ORW-1215") == ["pass"]
    a = tmp_path / "a"; a.mkdir()
    assert status(_rd(a, _log(a, looks_failed=24, looks_fb=15)), "ORW-1215") == ["FAIL"]


def test_orw52_and_orw1611_pass_at_one_fired_and_zero_is_na_not_fail(tmp_path):
    f = tmp_path / "wf.json"
    f.write_text(json.dumps({"eventTypes": {"phrase-echo": 3}}))
    g = {(x["card"], x["gate"]): x["status"] for x in l3.what_fired_gates(str(f))}
    assert g[("ORW-52", "a second-hand holder picked the player's words")] == "pass" and g[("ORW-1611", "a feud back on its sore point")] == "n/a"
    assert l3.what_fired_gates(None)[-1]["status"] == "n/a"


def test_orw781_counts_are_reported_and_the_card_stays_a_hand_check(tmp_path):
    rc, rep, out = run(tmp_path, season(tmp_path))
    assert status(rep, "ORW-781") == ["n/a"] and "ORW-781" in [h["card"] for h in rep["handChecks"]]
    assert {"ORW-52", "ORW-1611", "ORW-554", "ORW-1531"} <= {h["card"] for h in rep["handChecks"]}


def _commit_season(tmp, n_turns, counters_each):
    fe = tmp / "fe"
    fe.mkdir(exist_ok=True)
    rows = [{"ts": 1_000_000 + i, "session": "s", "turnId": "s#t%d" % i, "sentencesCut": 0, "counters": {"reading-calls": 1, **counters_each(i)}, "beltsFired": {}} for i in range(n_turns)]
    (fe / "orwell_sync_ledger.json").write_text(json.dumps({"user": rows}))
    return fe


def test_orw1300_wrong_commits_pending_until_the_review_file_then_pass_or_fail(tmp_path):
    fe = _commit_season(tmp_path, 40, lambda i: {"reading-commit:privacy": 1} if i % 2 else {"reading-commit:act-moveTo": 1, "reading-commit:promise": 1})
    rc, rep, out = run(tmp_path, fe)
    g = [x for x in rep["gates"] if x["gate"] == "wrong commits from the reading"][0]
    assert g["status"] == "PENDING" and "commits 60, sample to review 60" in g["value"] and rc == 0
    assert g["gate"] in [x["gate"] for x in rep["notMeasured"]]
    md = (out / "reading-commits.md").read_text()
    assert "turn s#t1: privacy" in md and "turn s#t0: act-moveTo" in md and "- promise: 20" in md
    review = tmp_path / "review.json"
    review.write_text(json.dumps({"reviewed": 60, "wrong": 1}))
    rc = l3.main(["--fe-data", str(fe), "--out", str(out), "--commit-review", str(review)])
    g = [x for x in json.loads((out / "l3-report.json").read_text())["gates"] if x["gate"] == "wrong commits from the reading"][0]
    assert g["status"] == "FAIL" and "commits 60, reviewed 60, wrong 1" in g["value"] and "review.json" in g["value"] and rc == 1  # 1 in 60 is over 1 in 200
    review.write_text(json.dumps({"reviewed": 60, "wrong": 0}))
    l3.main(["--fe-data", str(fe), "--out", str(out), "--commit-review", str(review)])
    assert [x["status"] for x in json.loads((out / "l3-report.json").read_text())["gates"] if x["gate"] == "wrong commits from the reading"] == ["pass"]


def test_orw1300_one_wrong_in_two_hundred_passes_and_the_sample_is_a_fixed_stride(tmp_path):
    ent = [{"turn": "t%d" % i, "kind": "k"} for i in range(450)]
    s1, s2 = l3.commit_sample(ent), l3.commit_sample(ent)
    assert len(s1) == 200 and s1 == s2 and s1[0]["turn"] == "t0" and s1[1]["turn"] == "t2" and len({c["turn"] for c in s1}) == 200
    assert l3.commit_sample(ent[:200]) == ent[:200]
    rows = [{"turnId": "t%d" % i, "counters": {"reading-commit:alliance": 1}} for i in range(450)]
    p = tmp_path / "r.json"
    p.write_text(json.dumps({"reviewed": 200, "wrong": 1}))
    assert l3.commit_gate(rows, str(p))[0][0]["status"] == "pass"
    p.write_text(json.dumps({"reviewed": 200, "wrong": 2}))
    assert l3.commit_gate(rows, str(p))[0][0]["status"] == "FAIL"
    p.write_text("not json")
    assert l3.commit_gate(rows, str(p))[0][0]["status"] == "PENDING"
    assert l3.commit_gate([{"counters": {}}], None)[0][0]["status"] == "n/a"


def _archive(tmp, rows):
    p = tmp / "llm-io.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows))
    return str(p)


def test_orw1248_deciding_calls_at_temperature_zero_list_the_ones_that_are_not(tmp_path):
    ok = [{"kind": "tool-call", "callSite": "reading-call", "request": {"temperature": 0.0}}, {"kind": "call", "callSite": "faithfulness", "request": {"temperature": 0}},
          {"kind": "stream", "callSite": "agent_loop.run", "request": {"temperature": 0.9}}]  # narration is not a deciding call
    g = l3.temperature_gates(_archive(tmp_path, ok))
    assert [x["status"] for x in g] == ["pass", "pass", "pass"] and g[-1]["value"] == "none off 0"
    bad = ok + [{"kind": "tool-call", "callSite": "reading-call", "request": {"temperature": 0.3}}, {"kind": "call", "callSite": "plan-commit", "request": {"temperature": None}}]
    g = l3.temperature_gates(_archive(tmp_path, bad))
    assert g[-1]["status"] == "FAIL" and "off 0: plan-commit, reading-call" in g[-1]["value"]
    assert [x["value"] for x in g if x["gate"] == "temperature 0: reading-call"] == ["1 at 0, 1 at 0.3"]
    assert l3.temperature_gates(None)[0]["status"] == "n/a" and l3.temperature_gates(_archive(tmp_path, [{"kind": "call", "request": {"temperature": 0}}]))[0]["status"] == "n/a"


def test_tc015_class_shares_are_read_against_95_and_uncounted_classes_say_so(tmp_path):
    rows = [{"counters": {"canon-recorded": 19, "canon-refused": 1, "scene-record:model": 9, "scene-record:asked": 1, "scene-record:recorded": 0}}]
    g = {x["card"]: x for x in l3.tc015_gates(rows)}
    assert g["ORW-1311"]["status"] == "pass" and g["ORW-1311"]["value"].startswith("19 of 20 (95.0%)")
    assert g["ORW-1314"]["status"] == "FAIL" and g["ORW-1314"]["value"].startswith("9 of 10 (90.0%)")
    assert [g[c]["status"] for c in ("ORW-1250", "ORW-1312", "ORW-1313")] == ["n/a"] * 3
    assert l3.tc015_gates([{"counters": {}}])[1]["status"] == "n/a"


def test_tc015_classes_c_and_d_read_their_own_kind_from_the_new_facts_split():
    """ORW-1312/1313: class c (biography) and class d (commitment) read their own share from the report's newFactsByKind, not the all-kinds share."""
    r = {"newFactsByKind": {"room-detail": {"introduced": 10, "recorded": 3}, "biography": {"introduced": 20, "recorded": 19},
                            "commitment": {"introduced": 10, "recorded": 8}}}
    g = {x["card"]: x for x in l3.tc015_gates([{"counters": {}}], r)}
    assert g["ORW-1312"]["status"] == "pass" and g["ORW-1312"]["value"].startswith("19 of 20 (95.0%)")
    assert g["ORW-1313"]["status"] == "FAIL" and g["ORW-1313"]["value"].startswith("8 of 10 (80.0%)")
    for none in (None, {}, {"newFactsByKind": {"biography": {"introduced": 0, "recorded": 0}}}, {"newFactsByKind": "junk"}):
        g = {x["card"]: x for x in l3.tc015_gates([{"counters": {}}], none)}
        assert g["ORW-1312"]["status"] == "n/a" and "not measured" in g["ORW-1312"]["value"]


def test_season_log_gates_count_plan_commits_photo_checks_look_rewrites_and_image_spend(tmp_path):
    log = tmp_path / "fe.log"
    log.write_text("\n".join([
        "[orwell] plan-commit outcome=read ms=12 scene=True moves=0 press=False pledge=False codes=[] user=u",
        "[orwell] plan-commit outcome=read ms=9 scene=False moves=0 press=False pledge=False codes=[] user=u",
        "[orwell] plan-commit outcome=failed ms=9 scene=False moves=2 press=False pledge=False codes=[] user=u",
        "[fit-audit] rewritten=4 of 6 owed=2",
        "[fit-audit] rewrite for h1 carried nothing usable (reply keys=[])",
        "WARN portraits:check-retry-spent s1: photo check still failing after one retry",
    ]) + "\n")
    (tmp_path / "image-spend.json").write_text(json.dumps({"date": "d", "count": 3, "usd": 0.15, "refused": 0}))
    g = {x["card"]: x for x in l3.season_log_gates(str(log), str(tmp_path))}
    assert g["ORW-1170"]["value"].startswith("3 plan-commit lines, 2 with a scene or a move")
    assert g["ORW-1456"]["status"] == "pass" and "1 retried once" in g["ORW-1456"]["value"]
    assert g["ORW-1457"]["status"] == "FAIL" and g["ORW-1457"]["value"].startswith("4 of 6 planned rewrites landed, 2 owed, 1 came back")
    assert g["ORW-1146"]["status"] == "n/a" and g["ORW-1146"]["value"].startswith("3 images")
    log.write_text("[orwell] x\nportraits:photo-unverified s2\n")
    assert {x["card"]: x for x in l3.season_log_gates(str(log), str(tmp_path))}["ORW-1456"]["status"] == "FAIL"


def test_season_log_gates_without_a_log_say_so(tmp_path):
    g = l3.season_log_gates(None, str(tmp_path))
    assert [x["status"] for x in g] == ["n/a"] * 4


def test_the_new_facts_share_is_read_against_95_and_unclassified_says_so():  # ORW-1274
    ok = l3.newfacts_gate({"newFactsShare": 0.96, "newFactsRecorded": 48, "newFactsIntroduced": 50, "newFactsReplies": 20})
    assert ok["status"] == "pass" and ok["value"] == "48 of 50 (96.0%) over 20 replies" and ok["bar"] == ">= 95%"
    low = l3.newfacts_gate({"newFactsShare": 0.67, "newFactsRecorded": 105, "newFactsIntroduced": 157, "newFactsReplies": 40})
    assert low["status"] == "FAIL"
    for r in ({"newFactsShare": "not measured"}, {}, {"newFactsShare": None}, {"newFactsShare": True}):
        assert l3.newfacts_gate(r)["status"] == "n/a"
