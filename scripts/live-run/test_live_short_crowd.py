"""ORW-1227: X1 counts how often one reply voices a whole room. A warning row, never a fail; counts and turn labels only."""
import importlib.util, pathlib
spec = importlib.util.spec_from_file_location("live_short", pathlib.Path(__file__).parent / "live_short.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)


def _t20(n_speakers, repeat=1):
    text = "\n".join(f"GU{chr(65 + i)}Guest Name{chr(97 + i)} — hello." for i in range(n_speakers) for _ in range(repeat))
    t = {"label": "premiere-4", "msg": "hi", "secs": 5, "phase": "premiere", "phase_before": "premiere", "week": 1, "clock": "12:00pm, Day 1", "clock_pre_send": None, "harness_jump": 0, "text": text, "settled": True, "timed_out": False, "new_bubbles": 1}
    checks = []
    def check(cid, ok, detail, severity="fail"): checks.append({"id": cid, "ok": bool(ok), "severity": severity, "detail": detail})
    try: ls.score([t], checks, check, 120)
    except Exception: pass  # other checks may need fields this minimal turn lacks; X1 runs first
    return next(c for c in checks if c["id"] == "X1-speakers-per-reply")


def test_a_small_reply_passes():
    assert _t20(3)["ok"]


def test_a_whole_room_reply_warns_with_counts_only():
    c = _t20(ls.CROWD_SPEAKERS)
    assert not c["ok"] and c["severity"] == "warn"
    assert "premiere-4" in c["detail"] and "Guest" not in c["detail"]


def test_the_threshold_is_inclusive_and_repeats_of_one_speaker_do_not_count():
    assert _t20(ls.CROWD_SPEAKERS - 1)["ok"]
    assert not _t20(ls.CROWD_SPEAKERS)["ok"]
    assert _t20(1, repeat=10)["ok"]
