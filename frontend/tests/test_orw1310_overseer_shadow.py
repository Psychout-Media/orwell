"""ORW-1310 (TC-4.10) slice 1: on a non-production deployment the unset overseer mode is SHADOW (it logs the levers it would pull and pulls none), production stays active,
an explicit dial wins, and the season report counts the levers it would have pulled (the removal gate reads zero). Invented ids only."""
import importlib

import pytest

ov = importlib.import_module("src.overseer")
ledger = importlib.import_module("src.orwell_sync_ledger")
report = importlib.import_module("src.orwell_accuracy_report")
U = "ov-shadow-u"


@pytest.fixture(autouse=True)
def _clean(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, "LEDGER_PATH", tmp_path / "orwell_sync_ledger.json")
    for k in ("ORWELL_SHADOW_EXTRACTORS", "ORWELL_DEPLOYMENT", "ORWELL_OVERSEER_MODE", "ORWELL_OVERSEER"):
        monkeypatch.delenv(k, raising=False)
    ledger.clear(U)


def test_production_and_unset_deployment_stay_active(monkeypatch):
    assert ov.overseer_mode() == "active"
    monkeypatch.setenv("ORWELL_DEPLOYMENT", "production")
    assert ov.overseer_mode() == "active"


def test_a_non_production_deployment_defaults_to_shadow_and_pulls_no_lever(monkeypatch):
    monkeypatch.setenv("ORWELL_DEPLOYMENT", "dev")
    assert ov.overseer_mode() == "shadow"  # the active branch at the stall junction is gated on == "active"


def test_an_explicit_dial_wins_over_the_non_production_default(monkeypatch):
    monkeypatch.setenv("ORWELL_DEPLOYMENT", "dev")
    monkeypatch.setenv("ORWELL_OVERSEER_MODE", "active")
    assert ov.overseer_mode() == "active"
    monkeypatch.setenv("ORWELL_OVERSEER_MODE", "off")
    assert ov.overseer_mode() == "off"


def test_it_shares_the_one_shadow_switch_with_the_extractors(monkeypatch):
    monkeypatch.setenv("ORWELL_SHADOW_EXTRACTORS", "1")
    assert ov.overseer_mode() == "shadow"
    monkeypatch.setenv("ORWELL_DEPLOYMENT", "dev")
    monkeypatch.setenv("ORWELL_SHADOW_EXTRACTORS", "0")
    assert ov.overseer_mode() == "active"


def test_the_season_report_counts_levers_it_would_have_pulled():
    for i in range(4):
        if i < 2:
            ledger.note_counter(U, "overseer-would:propose-record")
        ledger.record_turn(U, session="s1")
    r = ledger.accuracy_report(U)
    assert r["overseerWouldPull"] == {"propose-record": 2}
    assert "overseer would-pull: propose-record 2" in report.format_line(U, "s1", r)
    assert any("propose-record" in m for m in report.missed_targets(r))


def test_a_season_with_no_would_pull_says_nothing():
    ledger.record_turn(U, session="s1")
    r = ledger.accuracy_report(U)
    assert "would-pull" not in report.format_line(U, "s1", r) and not any("overseer" in m for m in report.missed_targets(r))
