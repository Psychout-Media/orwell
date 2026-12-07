"""ORW-1271 (TC-0.12): the accuracy report counts the sentences deleted from shown replies over a whole synthetic season, by guard, and a clean season counts 0.
The season is invented: 52 turns, 12 of them with cuts, 106 sentences in all. Invented guard ids and counts only; no text."""
import importlib

import pytest

ledger = importlib.import_module("src.orwell_sync_ledger")

# turn index -> {guard: sentences cut}; 12 turns, 106 sentences in all
CUTS = {
    2: {"zero-clock": 3}, 5: {"zero-clock": 2, "engine-count-wall": 4}, 9: {"scene-breaker": 21}, 13: {"zero-clock": 1},
    17: {"engine-count-wall": 8, "speaker-turn-seam": 14}, 21: {"role-claim": 2}, 26: {"scene-breaker": 18}, 31: {"zero-clock": 3},
    36: {"speaker-turn-seam": 12}, 40: {"engine-count-wall": 5, "zero-clock": 1}, 45: {"leak-scrub": 2}, 50: {"scene-breaker": 10},
}


@pytest.fixture(autouse=True)
def _tmp_store(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, "LEDGER_PATH", tmp_path / "orwell_sync_ledger.json")
    monkeypatch.setenv("ORWELL_TTFW_FILE", str(tmp_path / "ttfw.jsonl"))
    ledger.clear("p")


def _play(cuts):
    for i in range(52):
        for guard, n in (cuts.get(i) or {}).items():
            ledger.note_guard_sample("p", guard, "k", n, n * 40)
        ledger.record_turn("p", session="s1")


def test_the_season_count_is_the_sum_of_the_deleted_sentences_by_guard():
    assert sum(sum(v.values()) for v in CUTS.values()) == 106
    _play(CUTS)
    r = ledger.accuracy_report("p")
    assert r["turns"] == 52 and r["sentencesCut"] == 106 and r["repliesWithCuts"] == len(CUTS)
    want = {}
    for v in CUTS.values():
        for g, n in v.items():
            want[g] = want.get(g, 0) + n
    assert r["cutsByGuard"] == want


def test_a_season_with_no_deletions_counts_zero():
    _play({})
    r = ledger.accuracy_report("p")
    assert r["turns"] == 52 and r["sentencesCut"] == 0 and r["repliesWithCuts"] == 0 and r["cutsByGuard"] == {}
