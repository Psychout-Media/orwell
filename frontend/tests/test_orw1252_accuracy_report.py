"""ORW-1252 (turn contract step 7, report part) + ORW-1225 (a)(b): the season accuracy report is computed from the sync ledger, and the two
labelling gaps (stream call class, per-turn id) are closed. Invented ids only; numbers, never text."""
import asyncio
import importlib
import json
import re
import time

import pytest

ledger = importlib.import_module("src.orwell_sync_ledger")
ttfw = importlib.import_module("src.orwell_ttfw")


@pytest.fixture(autouse=True)
def _tmp_store(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, "LEDGER_PATH", tmp_path / "orwell_sync_ledger.json")
    monkeypatch.setenv("ORWELL_TTFW_FILE", str(tmp_path / "ttfw.jsonl"))
    ledger.clear("p")


def _turn(session="s1", **kw):
    ledger.record_turn("p", session=session, **kw)


def test_a_removal_is_counted_on_the_turn_row():
    ledger.note_guard_sample("p", "presence-wall", "phantom-placement", 3, 120)
    ledger.note_guard_sample("p", "knowledge-wall", "sealed-content", 2, 80)
    _turn()
    _turn()  # the buffer drained: the next turn starts at zero
    a, b = ledger.get_recent("p")
    assert a["sentencesCut"] == 5
    assert a["cutsByGuard"] == {"presence-wall": 3, "knowledge-wall": 2}
    assert b["sentencesCut"] == 0 and b["cutsByGuard"] == {}


def test_cut_counter_stores_no_text():
    ledger.note_guard_sample("p", "presence-wall", "phantom-placement", 1, 10)
    _turn()
    assert set(ledger.get_recent("p")[0]["cutsByGuard"]) == {"presence-wall"}


def test_report_from_a_ledger_with_known_counts():
    ledger.note_guard_sample("p", "presence-wall", "x", 4, 100)
    _turn(desync_detected=True, counters={"reply-redo": 1})
    _turn(counters={"fallback-line:engine-true": 1}, belts_fired={"exit-unvoiced-reground": 1})
    _turn(belts_fired={"ceremony-unvoiced-reground": 1, "forced-tool-fallback-line:turnIn": 1})
    _turn()
    r = ledger.accuracy_report("p")
    assert r["turns"] == 4
    assert r["sentencesCut"] == 4 and r["repliesWithCuts"] == 1
    assert r["cutsByGuard"] == {"presence-wall": 4}
    assert r["desyncTurns"] == 1
    assert r["redoTurns"] == 1 and r["redoRate"] == 0.25
    assert r["fallbackLineTurns"] == 2
    assert r["unvoicedEngineEventTurns"] == 2
    assert r["voicedRate"] == "not measured"
    assert r["ttfwMedianMs"] is None


def test_report_is_empty_not_wrong_with_no_turns():
    r = ledger.accuracy_report("p")
    assert r["turns"] == 0 and r["redoRate"] is None and r["sentencesCut"] == 0


def test_report_can_be_cut_to_one_season_session():
    ledger.note_guard_sample("p", "presence-wall", "x", 2, 10)
    _turn(session="old")
    _turn(session="new", desync_detected=True)
    r = ledger.accuracy_report("p", session="new")
    assert r["turns"] == 1 and r["desyncTurns"] == 1 and r["sentencesCut"] == 0


def test_ttfw_median_reads_the_timing_file(tmp_path):
    p = tmp_path / "ttfw.jsonl"
    p.write_text("\n".join(json.dumps({"ts": 1, "sid": "a", "ttfw_ms": v}) for v in (9000, 5000, 7000)) + "\nnot json\n")
    assert ttfw.median_ttfw_ms() == 7000
    assert ledger.accuracy_report("p")["ttfwMedianMs"] == 7000


def test_turn_id_is_per_turn_not_the_session_id():
    t1 = ledger.begin_turn("p")
    ledger.record_turn("p", session="sess", turn_id="sess", turn_token=t1)
    t2 = ledger.begin_turn("p")
    ledger.record_turn("p", session="sess", turn_id="sess", turn_token=t2)
    a, b = ledger.get_recent("p")
    assert a["turnId"] != "sess" and a["turnId"] != b["turnId"]
    assert a["turnId"].startswith("sess")


def test_stream_record_carries_the_call_class(monkeypatch):
    from src import llm_core, llm_trace
    seen = {}
    monkeypatch.setattr(llm_trace, "enabled", lambda: True)
    monkeypatch.setattr(llm_trace, "record_llm_call", lambda **kw: seen.update(kw))

    async def fake_impl(candidates, messages, **kw):
        seen["impl_kwargs"] = dict(kw)
        yield 'data: {"delta":"hi"}\n\n'

    monkeypatch.setattr(llm_core, "_stream_llm_with_fallback_impl", fake_impl)

    async def run():
        async for _ in llm_core.stream_llm_with_fallback([("u", "m", {})], [{"role": "user", "content": "x"}], call_class="narration"):
            pass
    asyncio.run(run())
    assert seen["call_class"] == "narration"
    assert "call_class" not in seen["impl_kwargs"]


# ---- repair round: the reviewer's invented ledger (two users, a junk row, bad types), one implementation of each number ----

def _reviewer_ledger(tmp_path):
    rows_a = [
        {"session": "s1", "sentencesCut": 3, "cutsByGuard": {"presence-wall": 3}, "counters": {"reply-redo": 1}},
        {"session": "s1", "sentencesCut": 2, "desyncDetected": True},
        {"session": "s1", "sentencesCut": "7"},          # a string is not an integer: unreadable
        {"session": "s1", "sentencesCut": True},         # a boolean is not a count: unreadable
        {"session": "s1", "sentencesCut": 1.5},          # nor is a float
        {"session": "s2", "sentencesCut": 4},
        {"session": "s2"},
        "junk row",
    ]
    rows_b = [{"session": "s9", "sentencesCut": 100}, {"session": "s9", "sentencesCut": 5}]
    p = tmp_path / "ledger.json"
    p.write_text(json.dumps({"alice": rows_a, "bob": rows_b}))
    (tmp_path / "ttfw.jsonl").write_text("\n".join(json.dumps({"ttfw_ms": v}) for v in (100, 200, 300, 400)) + "\n")
    return p


def test_non_integer_cut_values_are_unreadable_rows_not_cuts(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, "LEDGER_PATH", _reviewer_ledger(tmp_path))
    r = ledger.accuracy_report("alice", session="s1")
    assert r["unreadableRows"] == 3
    assert r["sentencesCut"] == 5 and r["repliesWithCuts"] == 2 and r["turns"] == 2
    assert r["ttfwMedianMs"] == 250  # one formula for the median
    whole = ledger.accuracy_report("alice")
    assert whole["unreadableRows"] == 4 and whole["sentencesCut"] == 9  # the junk row is unreadable too


def test_the_report_says_how_many_removal_sites_are_counted():
    r = ledger.accuracy_report("nobody")
    assert r["removalSitesCounted"] == len(ledger.REMOVAL_SITES_COUNTED)
    assert r["removalSitesKnown"] == len(ledger.REMOVAL_SITES_COUNTED) + len(ledger.REMOVAL_SITES_NOT_COUNTED)
    assert r["removalSitesKnown"] >= r["removalSitesCounted"]  # ORW-1271: every site is counted now, so the two are equal
    assert r["sentencesCutNote"] == "counted at %d of %d known removal sites" % (r["removalSitesCounted"], r["removalSitesKnown"])
    assert not set(ledger.REMOVAL_SITES_COUNTED) & set(ledger.REMOVAL_SITES_NOT_COUNTED)


def test_the_doctor_prints_what_the_report_function_returns(tmp_path, monkeypatch):
    import os
    import sys
    import subprocess
    p = _reviewer_ledger(tmp_path)
    monkeypatch.setattr(ledger, "LEDGER_PATH", p)
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    src = open(os.path.join(root, "deploy", "orwell-doctor.sh"), encoding="utf-8").read()
    fn = re.search(r"^accuracy_report_check\(\) \{.*?^\}\n", src, re.S | re.M).group(0)
    script = 'info() { echo "info: $*"; }\n' + fn + "\naccuracy_report_check\n"
    env = dict(os.environ, APP_DIR=root, ORWELL_PYTHON=sys.executable, ORWELL_SYNC_LEDGER=str(p), ORWELL_TTFW_FILE=str(tmp_path / "ttfw.jsonl"))
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env, timeout=60).stdout
    lines = [ln for ln in out.splitlines() if ln.startswith("info: accuracy")]
    a1 = ledger.accuracy_report("alice", session="s1")
    want = "info: accuracy alice season s1 (%d turns): sentences cut %d (in %d replies" % (a1["turns"], a1["sentencesCut"], a1["repliesWithCuts"])
    assert any(ln.startswith(want) for ln in lines), out
    assert any("alice season s1" in ln and "median time to first word 250ms" in ln and "unreadable rows 3" in ln for ln in lines), out
    assert any(ln.startswith("info: accuracy bob season s9 (2 turns): sentences cut 105") for ln in lines), out
    assert all("counted at" in ln for ln in lines), out


def test_the_ttfw_read_is_bounded_by_a_tail_and_the_file_by_a_cap(tmp_path, monkeypatch):
    p = tmp_path / "ttfw.jsonl"
    old = json.dumps({"ttfw_ms": 99999}) + "\n"
    new = json.dumps({"ttfw_ms": 100}) + "\n"
    with open(p, "w") as f:
        for _ in range(300000):
            f.write(old)
        for _ in range(2000):
            f.write(new)
    assert p.stat().st_size > 5_000_000
    reads = []
    real_open = open

    def spy(path, *a, **kw):
        h = real_open(path, *a, **kw)
        if str(path) == str(p):
            orig = h.read
            def counted(n=-1, _o=orig):
                d = _o(n)
                reads.append(len(d))
                return d
            h.read = counted
        return h
    with monkeypatch.context() as m:
        m.setattr("builtins.open", spy)
        assert ttfw.median_ttfw_ms() == 100  # only the tail was read
    assert sum(reads) < 400_000
    # the writer trims the file once it passes the cap, keeping the newest lines
    monkeypatch.setattr(ttfw, "JSONL_MAX_BYTES", 200_000)
    monkeypatch.setattr(ttfw, "JSONL_KEEP_LINES", 1000)
    rec = ttfw.TurnRecord("sid")
    rec.first_word()
    ttfw.end_turn(rec)
    assert p.stat().st_size < 200_000
    last = p.read_text().splitlines()[-1]
    assert json.loads(last)["ttfw_ms"] is not None


def test_player_voice_withheld_sentences_reach_the_turn_row(monkeypatch):
    import asyncio as _a
    from src import agent_loop, engine_read_cache, player_voice_guard as pvg
    monkeypatch.setattr(pvg, "enabled", lambda: True)
    monkeypatch.setattr(engine_read_cache, "peek", lambda *a, **k: {"started": True})
    monkeypatch.setattr(pvg, "screen", lambda text, msg, st, in_quote=False: ("kept.", [("f1", "one."), ("f2", "two.")]))
    kept, ops = _a.run(agent_loop._player_voice_guard("one. two. kept.", "p", "hello there", {}))
    assert kept == "kept." and len(ops) == 2
    _turn()
    assert ledger.get_recent("p")[0]["cutsByGuard"] == {"player-voice": 2}


def test_the_other_two_wired_sites_call_the_counter():
    """role-claim and comp-repeat removals call the counter (source check: their engine setup is too heavy for a unit test)."""
    import inspect
    from routes import chat_helpers
    from src import agent_loop
    assert 'note_guard_sample(user, "role-claim"' in inspect.getsource(chat_helpers._screen_role_claims_core)
    assert '_note_cut(owner, "comp-repeat"' in inspect.getsource(agent_loop._emit_guarded_scene)
    for site in ("_player_voice_guard", "_screen_role_claims_core", "_emit_guarded_scene (comp-repeat)"):
        assert site in ledger.REMOVAL_SITES_COUNTED


def _doctor_fn():
    import os
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    src = open(os.path.join(root, "deploy", "orwell-doctor.sh"), encoding="utf-8").read()
    return root, re.search(r"^accuracy_report_check\(\) \{.*?^\}\n", src, re.S | re.M).group(0)


def test_importing_the_report_module_pulls_in_no_app_code_and_creates_no_file(tmp_path):
    import os
    import subprocess
    import sys
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    mod = os.path.join(root, "frontend", "src", "orwell_accuracy_report.py")
    work = tmp_path / "work"
    work.mkdir()
    before = sorted(os.listdir(work))
    code = ("import importlib.util, sys\n"
            "spec = importlib.util.spec_from_file_location('acc_probe', sys.argv[1])\n"
            "m = importlib.util.module_from_spec(spec); sys.modules['acc_probe'] = m; spec.loader.exec_module(m)\n"
            "bad = [n for n in sys.modules if n.split('.')[0] in ('src', 'core', 'sqlalchemy', 'fastapi')]\n"
            "print('BAD', bad)\n")
    r = subprocess.run([sys.executable, "-I", "-c", code, mod], cwd=work, capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == "BAD []", r.stdout + r.stderr
    assert sorted(os.listdir(work)) == before
    # and running it as the doctor does reads only: nothing is created beside the ledger or in the working directory
    led = tmp_path / "data"
    led.mkdir()
    (led / "orwell_sync_ledger.json").write_text(json.dumps({"alice": [{"session": "s1", "sentencesCut": 2}]}))
    snap = sorted(os.listdir(led))
    r = subprocess.run([sys.executable, "-I", mod, str(led / "orwell_sync_ledger.json")], cwd=work, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout.startswith("accuracy alice season s1 (1 turns): sentences cut 2"), r.stdout + r.stderr
    assert sorted(os.listdir(led)) == snap and sorted(os.listdir(work)) == before


def test_the_doctor_runs_the_report_by_path_never_importing_the_app():
    _, fn = _doctor_fn()
    assert "orwell_accuracy_report.py" in fn and " -I " in fn and "timeout" in fn
    assert "from src" not in fn and "import " not in fn


def test_a_hung_interpreter_cannot_hang_the_doctor(tmp_path):
    import os
    import subprocess
    root, fn = _doctor_fn()
    fake = tmp_path / "py"
    fake.write_text("#!/bin/sh\nsleep 30\n")
    fake.chmod(0o755)
    led = tmp_path / "l.json"
    led.write_text("{}")
    script = 'info() { echo "info: $*"; }\n' + fn + "\naccuracy_report_check\necho rc=$?\n"
    env = dict(os.environ, APP_DIR=root, ORWELL_PYTHON=str(fake), ORWELL_SYNC_LEDGER=str(led), ORWELL_ACCURACY_TIMEOUT_S="1")
    t0 = time.time()
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env, timeout=20).stdout
    assert time.time() - t0 < 10
    assert "info: accuracy: report unavailable\n" in out and "rc=0" in out, out


def test_counters_are_a_separate_field_and_never_enter_the_belts():
    """ORW-1252 repair: a redo or a plain-line fallback is a measurement; the turn's belts stay exactly what fired as a correction."""
    ledger.note_counter("p", "reply-redo")
    ledger.note_counter("p", "fallback-line:cutaway")
    _turn()
    _turn()
    a, b = ledger.get_recent("p")
    assert a["beltsFired"] == {} and a["drivenBy"] == "none"
    assert a["counters"] == {"reply-redo": 1, "fallback-line:cutaway": 1}
    assert b["counters"] == {}
    assert ledger.get_belt_totals("p") == {}
    r = ledger.accuracy_report("p")
    assert r["redoTurns"] == 1 and r["fallbackLineTurns"] == 1


def test_mid_talk_departures_are_counted_and_the_voiced_share_is_reported():
    """Ryne 12-03: the season report counts mid-talk departures (a houseguest in an active talk with the player leaves), target 100% voiced."""
    _turn(counters={"exits-handed": 3, "exits-unvoiced": 1, "exits-midtalk": 2, "exits-midtalk-unvoiced": 1})
    _turn(counters={"exits-handed": 1, "exits-midtalk": 1})
    _turn()
    r = ledger.accuracy_report("p")
    assert r["exitsHanded"] == 4 and r["exitsUnvoiced"] == 1 and r["exitsVoicedRate"] == 0.75
    assert r["midTalkDepartures"] == 3 and r["midTalkUnvoiced"] == 1 and r["midTalkVoicedRate"] == 0.667


def test_no_exits_means_no_rate_not_a_perfect_one():
    _turn()
    r = ledger.accuracy_report("p")
    assert r["midTalkDepartures"] == 0 and r["midTalkVoicedRate"] is None and r["exitsVoicedRate"] is None
    line = importlib.import_module("src.orwell_accuracy_report").format_line("p", "s1", r)
    assert "mid-talk departures 0 (voiced n/a, target 100%)" in line


def test_check_exits_voiced_counts_what_it_was_handed_and_what_the_reply_missed():
    ch = importlib.import_module("routes.chat_helpers")
    ch.note_exits_for_voicing("p", {"sinceSend": {"left": [
        {"id": "a", "name": "Alpha Seat", "toName": "the kitchen", "midTalk": True},
        {"id": "b", "name": "Bravo Desk", "toName": "the garden"}]}})
    ch.check_exits_voiced("p", "Alpha Seat mutters something and walks out to the kitchen.")  # Alpha voiced, Bravo not
    _turn()
    r = ledger.accuracy_report("p")
    assert (r["exitsHanded"], r["exitsUnvoiced"]) == (2, 1)
    assert (r["midTalkDepartures"], r["midTalkUnvoiced"]) == (1, 0) and r["midTalkVoicedRate"] == 1.0


def test_every_guard_that_records_a_cut_feeds_the_sentence_count_once():
    """ORW-1271 (TC-0.12): a guard cut recorded through `guard_cuts.record_cut` adds its sentences to the turn row's `sentencesCut` (one count, never two), a rewrite and a whole-draft line add none, and the
    guards that count at their own site are not counted a second time."""
    from src import guard_cuts
    guard_cuts.record_cut("refusal", "I cannot do that. Sorry about it.", "p")                        # two sentences
    guard_cuts.record_cut("fourth-wall", "Cut.", "p")                                                # one
    guard_cuts.record_cut("outcome-guard", "A draft that was replaced.", "p", rewrite=True)          # a rewrite: not a removal from a shown reply
    guard_cuts.record_cut("one-check", "Whole draft swapped.", "p", turn=False)                      # the check's whole-draft line: not counted
    guard_cuts.record_cut("player-voice", "Counted at its own site. Not here.", "p")                 # counts itself with note_guard_sample, so not again here
    _turn()
    row = ledger.get_recent("p")[0]
    assert row["sentencesCut"] == 3 and row["cutsByGuard"] == {"refusal": 2, "fourth-wall": 1}, row


def test_a_stub_turn_with_two_arrivals_one_voiced_gives_fifty_percent():
    """ORW-1273 (TC-0.14 criterion 2): the engine hands two arrivals, the reply voices one: the report's voiced share is 50% and it is flagged below the 95% target."""
    ch = importlib.import_module("routes.chat_helpers")
    ch.note_exits_for_voicing("p", {"sinceSend": {"arrived": ["Alpha Seat", "Bravo Desk"]}})
    ch.check_exits_voiced("p", "Alpha Seat walks in from the garden and drops onto the couch. Nobody else says a word.")
    _turn()
    r = ledger.accuracy_report("p")
    assert (r["arrivalsHanded"], r["arrivalsUnvoiced"]) == (2, 1)
    assert r["voicedRate"] == 0.5 and r["voicedBelowTarget"] is True and r["voicedEventsHanded"] == 2
    line = importlib.import_module("src.orwell_accuracy_report").format_line("p", "s1", r)
    assert "share voiced: 50%, target 95%, BELOW TARGET" in line


def test_exits_and_arrivals_count_together_and_a_voiced_group_meets_the_target():
    ch = importlib.import_module("routes.chat_helpers")
    ch.note_exits_for_voicing("p", {"sinceSend": {"arrived": ["Alpha Seat"], "left": [{"id": "b", "name": "Bravo Desk", "toName": "the kitchen"}]}})
    ch.check_exits_voiced("p", "Bravo Desk heads off to the kitchen. A moment later Alpha Seat comes in through the door.")
    _turn()
    r = ledger.accuracy_report("p")
    assert r["voicedEventsHanded"] == 2 and r["voicedRate"] == 1.0 and r["voicedBelowTarget"] is False
    assert "share voiced: 100%, target 95%;" in importlib.import_module("src.orwell_accuracy_report").format_line("p", "s1", r)


def test_an_arrival_named_in_one_sentence_and_walking_in_the_next_counts_as_voiced_and_a_name_alone_does_not():
    ch = importlib.import_module("routes.chat_helpers")
    assert ch._arrival_unvoiced("Alpha Seat laughs at something. She steps into the room.", "Alpha Seat") is False
    assert ch._arrival_unvoiced("Alpha Seat laughs at something across the room.", "Alpha Seat") is True
    assert ch._arrival_unvoiced("Someone walks in.", "Alpha Seat") is True
