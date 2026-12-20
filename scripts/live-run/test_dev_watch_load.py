"""ORW-879 / ORW-109: the live-run watcher defers a poll while the 1-minute load is over the cap (default 12), keeps a daily run budget (4 runs per local day,
a minimum gap between run starts), and runs it otherwise."""
import os, pathlib, shutil, subprocess

SRC = pathlib.Path(__file__).parent / "dev_watch.sh"


def _poll(tmp_path, load, cap=None, cores="8", extra=None):
    here = tmp_path / "live-run"; here.mkdir(exist_ok=True)
    shutil.copy(SRC, here / "dev_watch.sh")
    marker = tmp_path / "ran"
    (here / "run_short.sh").write_text(f"#!/usr/bin/env bash\ntouch {marker}\necho 'LIVE-SHORT PASS abc /r'\n"); (here / "run_short.sh").chmod(0o755)
    kit = tmp_path / "kit"; kit.mkdir(exist_ok=True)
    state = tmp_path / "state"
    (kit / "slot.sh").write_text(f"RIG_STATE_DIR={state}\nRIG_SUFFIX=-2\n")
    la = tmp_path / "loadavg"; la.write_text(f"{load} 1.00 1.00 1/200 123\n")
    env = {**os.environ, "ORWELL_KIT": str(kit), "LOADAVG_FILE": str(la), "CORES": cores}
    if cap is not None:
        env["LOAD_CAP"] = str(cap)
    env.update(extra or {})
    r = subprocess.run(["bash", str(here / "dev_watch.sh"), "--once"], env=env, capture_output=True, text=True, timeout=30)
    return r, marker.exists(), state


def test_load_over_the_default_cap_defers_and_logs_without_running(tmp_path):
    r, ran, state = _poll(tmp_path, "15.20")
    assert r.returncode == 0, r.stderr
    assert not ran, "run_short.sh must not be called while the load is over the cap (the sha stays unmarked for the next poll)"
    assert "DEFERRED load=15.20 cap=12" in r.stdout
    assert "DEFERRED" in (state / "watch-deferred-2.log").read_text()
    assert not (state / "watch-2.log").exists(), "a deferral is not a verdict: the verdict log stays untouched"


def test_load_at_or_under_the_cap_runs(tmp_path):
    for load in ("12.00", "9.50", "0.40"):   # the default cap is 12 whatever the core count (ORW-109)
        r, ran, state = _poll(tmp_path, load)
        assert ran, load
        assert "LIVE-SHORT PASS" in r.stdout
        (tmp_path / "ran").unlink()
        (state / "watch-runs-2.log").unlink()   # each load is its own first run of the day


def test_load_cap_override(tmp_path):
    r, ran, _ = _poll(tmp_path, "3.00", cap=2)
    assert not ran and "DEFERRED load=3.00 cap=2" in r.stdout


DAY = "2026-12-19"
T0 = 1_766_160_000


def _runs(state):
    p = state / "watch-runs-2.log"
    return p.read_text().splitlines() if p.exists() else []


def test_a_run_is_counted_against_the_day_with_its_start_time(tmp_path):
    r, ran, state = _poll(tmp_path, "0.40", extra={"TODAY": DAY, "NOW": str(T0)})
    assert ran and r.returncode == 0, r.stderr
    assert _runs(state) == [f"{DAY} {T0} LIVE-SHORT PASS abc"]


def test_the_fifth_run_of_a_local_day_is_skipped(tmp_path):
    for i in range(4):
        r, ran, state = _poll(tmp_path, "0.40", extra={"TODAY": DAY, "NOW": str(T0 + i * 4 * 3600)})
        assert ran, (i, r.stdout)
        (tmp_path / "ran").unlink()
    r, ran, state = _poll(tmp_path, "0.40", extra={"TODAY": DAY, "NOW": str(T0 + 17 * 3600)})
    assert not ran and "SKIPPED-BUDGET daily cap: 4 of 4 runs on 2026-12-19" in r.stdout
    assert len(_runs(state)) == 4 and "SKIPPED-BUDGET" in (state / "watch-deferred-2.log").read_text()
    assert len((state / "watch-2.log").read_text().splitlines()) == 4, "a budget skip is not a verdict"
    r, ran, _ = _poll(tmp_path, "0.40", extra={"TODAY": "2026-12-20", "NOW": str(T0 + 24 * 3600)})
    assert ran, "a new local day starts a new budget"


def test_a_poll_inside_the_gap_is_skipped_so_merges_never_get_one_run_each(tmp_path):
    _poll(tmp_path, "0.40", extra={"TODAY": DAY, "NOW": str(T0)})
    (tmp_path / "ran").unlink()
    r, ran, _ = _poll(tmp_path, "0.40", extra={"TODAY": DAY, "NOW": str(T0 + 20 * 60)})
    assert not ran and "SKIPPED-BUDGET gap: the last run started 20 min ago (minimum 180)" in r.stdout
    r, ran, _ = _poll(tmp_path, "0.40", extra={"TODAY": DAY, "NOW": str(T0 + 181 * 60)})
    assert ran


def test_budget_overrides(tmp_path):
    _poll(tmp_path, "0.40", extra={"TODAY": DAY, "NOW": str(T0), "MAX_RUNS_PER_DAY": "1", "MIN_GAP_MINUTES": "0"})
    (tmp_path / "ran").unlink()
    r, ran, _ = _poll(tmp_path, "0.40", extra={"TODAY": DAY, "NOW": str(T0 + 60), "MAX_RUNS_PER_DAY": "1", "MIN_GAP_MINUTES": "0"})
    assert not ran and "daily cap: 1 of 1" in r.stdout


def test_a_busy_or_already_run_poll_does_not_use_the_budget(tmp_path):
    here = tmp_path / "live-run"
    _poll(tmp_path, "0.40", extra={"TODAY": DAY, "NOW": str(T0)})
    (state := tmp_path / "state" / "watch-runs-2.log").unlink()
    (here / "run_short.sh").write_text("#!/usr/bin/env bash\necho 'LIVE-SHORT BUSY (another live run holds rig slot 2)'\nexit 3\n")
    shutil.copy(SRC, here / "dev_watch.sh")
    env = {**os.environ, "ORWELL_KIT": str(tmp_path / "kit"), "LOADAVG_FILE": str(tmp_path / "loadavg"), "TODAY": DAY, "NOW": str(T0)}
    r = subprocess.run(["bash", str(here / "dev_watch.sh"), "--once"], env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and not state.exists()
