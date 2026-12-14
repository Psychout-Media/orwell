"""ORW-1640: one slow turn is flagged (turn:slow, a counted soft failure on /admin/status); a fast turn is not. No model, no engine: the timing record runs on an injected clock."""
import pytest

from src import log_rings, orwell_ttfw as tt


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("ORWELL_TTFW_FILE", str(tmp_path / "ttfw.jsonl"))
    tt.clear_ring()
    seen = []
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **kw: seen.append((cls, str(exc), kw)))
    yield seen
    tt.clear_ring()


def _turn(seconds_to_first, seconds_to_whole):
    t = {"now": 100.0}
    rec = tt.TurnRecord("session-a", clock=lambda: t["now"])
    t["now"] += seconds_to_first
    rec.first_word()
    t["now"] = 100.0 + seconds_to_whole
    return tt.end_turn(rec)


def _bound(monkeypatch, value):
    import src.settings as st
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: value if k == "game_slow_turn_ms" else d)


def test_a_turn_past_the_bound_is_flagged_once_with_its_split(_env, monkeypatch):
    _bound(monkeypatch, 30000)
    line = _turn(20, 61)
    assert line["whole_ms"] == 61000
    assert len(_env) == 1
    cls, what, kw = _env[0]
    assert cls == "turn:slow" and "61000" in what and "30000" in what
    assert kw["whole_ms"] == 61000 and kw["ttfw_ms"] == 20000 and kw["corrected"] is None
    assert kw["sid"] == line["sid"]


def test_a_fast_turn_and_a_turn_at_the_bound_are_not_flagged(_env, monkeypatch):
    _bound(monkeypatch, 30000)
    _turn(3, 9)
    _turn(10, 30)
    assert _env == []


def test_the_bound_is_the_setting_and_a_bad_value_falls_back(_env, monkeypatch):
    _bound(monkeypatch, 10000)
    _turn(3, 12)
    assert len(_env) == 1
    _bound(monkeypatch, "not a number")
    assert tt.slow_turn_ms() == tt.SLOW_TURN_MS_DEFAULT
    _bound(monkeypatch, 0)
    assert tt.slow_turn_ms() == tt.SLOW_TURN_MS_DEFAULT


def test_an_unnarrated_turn_is_not_flagged_and_a_failing_recorder_never_breaks_the_turn(_env, monkeypatch):
    _bound(monkeypatch, 1000)
    rec = tt.TurnRecord("session-b", clock=lambda: 1.0)
    assert tt.end_turn(rec) is None and _env == []

    def boom(*a, **k):
        raise RuntimeError("telemetry down")
    monkeypatch.setattr(log_rings, "record_soft_failure", boom)
    line = _turn(1, 5)
    assert line is not None and line["whole_ms"] == 5000


def test_the_default_bound_is_30_seconds_in_code_and_settings():
    import src.settings as st
    assert tt.SLOW_TURN_MS_DEFAULT == 30000
    assert st.DEFAULT_SETTINGS["game_slow_turn_ms"] == 30000
