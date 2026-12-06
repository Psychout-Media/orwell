"""ORW-879: the live-run watcher defers a poll while the 1-minute load is over the cap, and runs it otherwise."""
import os, pathlib, shutil, subprocess

SRC = pathlib.Path(__file__).parent / "dev_watch.sh"


def _poll(tmp_path, load, cap=None, cores="8"):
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
    r = subprocess.run(["bash", str(here / "dev_watch.sh"), "--once"], env=env, capture_output=True, text=True, timeout=30)
    return r, marker.exists(), state


def test_load_over_the_core_count_defers_and_logs_without_running(tmp_path):
    r, ran, state = _poll(tmp_path, "15.20")
    assert r.returncode == 0, r.stderr
    assert not ran, "run_short.sh must not be called while the load is over the cap (the sha stays unmarked for the next poll)"
    assert "DEFERRED load=15.20 cap=8" in r.stdout
    assert "DEFERRED" in (state / "watch-deferred-2.log").read_text()
    assert not (state / "watch-2.log").exists(), "a deferral is not a verdict: the verdict log stays untouched"


def test_load_at_or_under_the_cap_runs(tmp_path):
    for load in ("8.00", "0.40"):
        r, ran, state = _poll(tmp_path, load)
        assert ran, load
        assert "LIVE-SHORT PASS" in r.stdout
        (tmp_path / "ran").unlink()


def test_load_cap_override(tmp_path):
    r, ran, _ = _poll(tmp_path, "3.00", cap=2)
    assert not ran and "DEFERRED load=3.00 cap=2" in r.stdout
