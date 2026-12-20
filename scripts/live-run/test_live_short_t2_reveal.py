"""ORW-1766: T2-real-scene lets a short staged-finale reveal beat pass (recognised by the finale stage, not length) and still fails guard-shell text."""
import importlib.util, pathlib
spec = importlib.util.spec_from_file_location("live_short", pathlib.Path(__file__).parent / "live_short.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)


def _t2(text, sig, pre=None):
    t = {"label": "finale-1", "msg": "watch", "secs": 5, "phase": "finale", "phase_before": "finale", "week": 1, "clock": "12:00pm, Day 2", "clock_pre_send": None, "harness_jump": 0, "text": text, "settled": True, "timed_out": False, "new_bubbles": 1, "pending": None, "finale_sig": sig, "finale_sig_pre": pre}
    checks = []
    def check(cid, ok, detail, severity="fail"): checks.append({"id": cid, "ok": bool(ok), "severity": severity, "detail": detail})
    ls.score([t], checks, check, 120)
    return {c["id"]: c for c in checks if c["id"].startswith(("T2-", "T2b-thin"))}


def test_short_reveal_beat_passes():
    r = _t2("A short read-out.", ["reveal", 3, "abc123", False], ["reveal", 2, "abc123", False])
    assert r["T2-real-scene[finale-1]"]["ok"] and "T2b-thin-reply[finale-1]" not in r


def test_short_turn_outside_reveal_still_fails():
    assert not _t2("A short read-out.", ["vote", 0, None, False])["T2-real-scene[finale-1]"]["ok"]
    assert not _t2("A short read-out.", None)["T2-real-scene[finale-1]"]["ok"]
    # stage stays `reveal` after the crown: a short reply that read out no new vote is not a reveal beat
    assert not _t2("A short read-out.", ["reveal", 3, "abc123", True], ["reveal", 3, "abc123", True])["T2-real-scene[finale-1]"]["ok"]


def test_guard_shell_text_fails_even_on_a_reveal_beat():
    assert not _t2("Say that again?", ["reveal", 3, "abc123", False], ["vote", 0, None, False])["T2-real-scene[finale-1]"]["ok"]


def test_reveal_tally_is_sorted_counts_without_names():
    v = {"reveals": [{"votedFor": {"id": "a", "name": "X"}}, {"votedFor": {"id": "b", "name": "Y"}}, {"votedFor": {"id": "a", "name": "X"}}]}
    assert ls.reveal_tally(v) == [2, 1] and ls.reveal_tally(None) is None and ls.reveal_tally({}) == []


class _Eng:
    def call(self, name): return {"winner": {"name": "W"}}


def test_the_finale_view_is_read_once_finished_so_the_winner_is_kept():
    assert ls.finale_winner(ls.finale_view_read(_Eng(), {"phase": "complete", "finished": True})) == "W"
    assert ls.finale_view_read(_Eng(), {"phase": "house"}) is None
