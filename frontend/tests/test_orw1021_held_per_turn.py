"""ORW-1021: the held-per-turn metric (share of turns with a guard hold/cut/withhold, by guard id) and its alert above 2 percent."""
import importlib

ledger = importlib.import_module("src.orwell_sync_ledger")


def _rows(n_held, n_total, guard="guard-a"):
    return [({"sentencesCut": 1, "cutsByGuard": {guard: 1}} if i < n_held else {"sentencesCut": 0, "cutsByGuard": {}}) for i in range(n_total)]


def test_none_held_is_zero_and_no_alert():
    r = ledger.held_per_turn(_rows(0, 100))
    assert (r["share"], r["turns"], r["held"], r["byGuard"], r["alert"]) == (0.0, 100, 0, {}, False)


def test_exactly_at_the_line_does_not_alert_and_just_over_does():
    assert ledger.held_per_turn(_rows(2, 100))["alert"] is False  # 2.0 percent is not above 2 percent
    assert ledger.held_per_turn(_rows(3, 100))["alert"] is True


def test_too_few_turns_never_alert():
    r = ledger.held_per_turn(_rows(1, 10))
    assert r["share"] == 0.1 and r["alert"] is False


def test_by_guard_counts_turns_and_includes_the_cut_ledger():
    rows = _rows(2, 60, "guard-a") + [
        {"cutLedger": {"rule-x": {"cuts": 2, "chars": 40}, "round-text-mismatch": {"cuts": 1, "chars": 0}}},
        {"sentencesCut": 1},  # a cut with no guard id on the row
        {"cutLedger": {"rule-x": {"cuts": 0, "chars": 0}}},  # nothing held
    ]
    r = ledger.held_per_turn(rows)
    assert r["byGuard"] == {"guard-a": 2, "rule-x": 1, "unattributed": 1}
    assert r["held"] == 4 and r["turns"] == 63


def test_only_the_window_is_counted():
    rows = _rows(5, 5) + _rows(0, 50)
    assert ledger.held_per_turn(rows, window=50)["held"] == 0


def test_health_snapshot_carries_the_field(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, "LEDGER_PATH", tmp_path / "orwell_sync_ledger.json")
    ledger.clear("u")
    for _ in range(60):
        ledger.record_turn("u", session="s")
    for _ in range(3):
        ledger.note_guard_sample("u", "guard-a", "reason", 1, 10)
        ledger.record_turn("u", session="s")
    from routes import admin_health_routes as h
    sec = h._held_per_turn_section("u")
    assert sec["turns"] == 63 and sec["held"] == 3 and sec["byGuard"] == {"guard-a": 3} and sec["alert"] is True
    assert "held-per-turn" in [a["code"] for a in h._compute_alarms({}, held_per_turn=sec)]
    assert "held-per-turn" not in [a["code"] for a in h._compute_alarms({}, held_per_turn={**sec, "alert": False})]
