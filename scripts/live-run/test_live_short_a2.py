import importlib.util, pathlib
spec = importlib.util.spec_from_file_location("live_short", pathlib.Path(__file__).parent / "live_short.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)


def _a2(series, total=None, stage="entrances"):
    turns = [{"label": f"premiere-{i + 1}", "msg": "m", "secs": 5, "phase": "premiere", "phase_before": "premiere", "week": 1, "clock": None, "clock_pre_send": None, "harness_jump": 0, "text": "", "settled": True, "timed_out": False, "new_bubbles": 1, "pending": None,
              "inside": n, "inside_total": total, "entrance_stage": stage} for i, n in enumerate(series)]
    checks = []
    def check(cid, ok, detail, severity="fail"): checks.append({"id": cid, "ok": bool(ok), "detail": detail})
    ls.score(turns, checks, check, 120)
    return [c for c in checks if c["id"] == "A2-arrivals-progress"][0]


def test_a_count_that_stalls_below_the_full_house_is_red():
    assert not _a2([3, 4, 4, 4, 4, 4, 4, 4, 4, 5], total=16)["ok"]


def test_a_full_house_that_stays_full_is_green():  # run 3: all in by message 4, then flat while production waits to call the circle
    assert _a2([13, 13, 14, 14, 16, 16, 16, 16, 16, 16], total=16)["ok"]


def test_with_no_recorded_total_every_flat_stretch_counts_as_before():  # an older report: nothing says the house is full
    assert not _a2([9, 9, 9, 9, 9, 9, 9, 9])["ok"]


def test_the_house_size_is_not_hard_coded():
    assert _a2([5, 6, 6, 8, 8, 8, 8, 8, 8, 8], total=8)["ok"]
    assert not _a2([5, 6, 6, 6, 6, 6, 6, 6, 6, 6], total=8)["ok"]


def test_a_flat_stretch_after_the_toast_opens_is_not_counted():
    assert _a2([3, 3, 3, 3, 3, 3, 3, 4], total=16, stage="toast")["ok"]
