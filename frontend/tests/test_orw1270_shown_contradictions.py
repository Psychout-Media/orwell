"""ORW-1270 / ORW-1272 (TC-0.11, TC-0.13): the season report counts replies shown with a closed-fact contradiction, and a plain-line fallback counts as out of sync."""
import asyncio

import pytest

from src import one_check, one_check_turn
from src import orwell_accuracy_report as R
from src import orwell_sync_ledger as L


def _turn(monkeypatch, draft, kind="part-of-day", mode=one_check.MODE_COUNT, rewritten="", when=lambda t: "evening" in t):
    got = {}
    monkeypatch.setattr(L, "note_counter", lambda user, name, n=1: got.__setitem__(name, got.get(name, 0) + n))
    one_check.reset_registry()
    try:
        one_check.register_rule("probe-rule", kind, lambda t, s, c: [one_check.Hit(1, (0, 4), t)] if when(t) else [], mode=mode)
        monkeypatch.setattr("src.one_check_rules.register_all", lambda: None)

        async def rw(m):
            return rewritten
        v = asyncio.run(one_check_turn.check_turn("probe-owner", draft, messages=[], rewrite=rw, reader=lambda o: {"phase": "veto", "timeOfDay": "night", "beatSeq": 1}))
    finally:
        one_check.reset_registry()
    return v, got


def test_evening_said_at_night_and_shown_counts_one(monkeypatch):
    v, got = _turn(monkeypatch, "It is a quiet evening.")
    assert v.result == "pass" and got.get("contradiction-shown") == 1 and got.get("one-check-ran") == 1


def test_a_clean_reply_and_a_non_fact_rule_count_none(monkeypatch):
    assert "contradiction-shown" not in _turn(monkeypatch, "It is a quiet night.")[1]
    assert "contradiction-shown" not in _turn(monkeypatch, "It is a quiet evening.", kind="out-of-character")[1]


def test_a_contradiction_rewritten_away_is_not_shown(monkeypatch):
    v, got = _turn(monkeypatch, "It is a quiet evening.", mode=one_check.MODE_FINDING, rewritten="It is a quiet night.")
    assert v.result == "rewritten" and "contradiction-shown" not in got and "fallback-line:one-check" not in got


def test_a_plain_line_turn_is_a_fallback_and_nothing_wrong_was_shown(monkeypatch):
    v, got = _turn(monkeypatch, "It is a quiet evening.", mode=one_check.MODE_FINDING, rewritten="Still evening.")
    assert v.result in ("plain", "pause") and "contradiction-shown" not in got
    assert got.get("fallback-line:one-check", 0) == (1 if v.result == "plain" else 0)


def _row(ts, counters):
    return {"ts": ts, "turnId": f"t{ts}", "session": "s1", "counters": counters}


def test_the_report_counts_them_and_names_the_missed_targets():
    r = R.report_from_rows([_row(1, {"one-check-ran": 1, "contradiction-shown": 1}), _row(2, {"one-check-ran": 1, "fallback-line:one-check": 1}), _row(3, {})])
    assert (r["contradictionsShown"], r["repliesChecked"], r["desyncTurns"], r["fallbackLineTurns"]) == (1, 2, 1, 1)
    assert any("contradicting a game fact: 1" in m for m in R.missed_targets(r))
    assert "contradicting replies shown 1 (of 2 checked)" in R.format_line("u", "s1", r)


def test_with_no_checked_reply_it_is_not_measured_and_not_a_miss():
    r = R.report_from_rows([_row(1, {})])
    assert r["contradictionsShown"] == "not measured"
    assert not any("contradicting" in m for m in R.missed_targets(r))
