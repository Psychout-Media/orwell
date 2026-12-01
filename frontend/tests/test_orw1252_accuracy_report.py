"""ORW-1252 (turn contract step 7, report part) + ORW-1225 (a)(b): the season accuracy report is computed from the sync ledger, and the two
labelling gaps (stream call class, per-turn id) are closed. Invented ids only; numbers, never text."""
import asyncio
import importlib
import json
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
    _turn(desync_detected=True, belts_fired={"reply-redo": 1})
    _turn(belts_fired={"fallback-line:engine-true": 1, "exit-unvoiced-reground": 1})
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
