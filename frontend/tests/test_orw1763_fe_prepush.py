"""ORW-1763: the front end's pre-push plan (frontend/scripts/fe_prepush.py).

The whole FE suite (~19,100 tests) does not fit a pre-push run: the browser lane alone is ~8,000 test-seconds that CI spreads over fourteen runners. The plan
runs the whole non-browser lane as CI's fe-unit does, plus only the browser files a change can reach, plus the harness lanes CI runs on shard 1 when touched.
These tests pin the selection and keep the non-browser step in step with CI. Name-agnostic: roles only."""
from __future__ import annotations

import importlib.util
import os
import re

FE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CI = os.path.join(os.path.dirname(FE), ".github", "workflows", "ci.yml")


def _load():
    spec = importlib.util.spec_from_file_location("fe_prepush", os.path.join(FE, "scripts", "fe_prepush.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


P = _load()


def _flat(step):
    return " ".join(step)


YES = lambda changed: True   # noqa: E731  stand-ins for CI's path filter, so the selection tests do not depend on it
NO = lambda changed: False   # noqa: E731


def test_no_front_end_change_runs_nothing():
    p = P.plan(["LICENSE", "README.md"], 8)
    assert p["steps"] == [] and p["browser"] == [] and not p["frontend"]


def test_the_lane_decision_is_ci_path_filter_not_the_frontend_folder():
    """CI's fe-unit also runs for the engine files, deploy scripts and harness scripts the FE tests read (ci/path-lanes.sh); the plan asks that script."""
    assert P.ci_frontend_lane(["frontend/app.py"]) is True
    assert P.ci_frontend_lane(["src/engine/momentPrompts.ts"]) is True
    assert P.ci_frontend_lane(["deploy/orwell-backup.sh"]) is True
    assert P.ci_frontend_lane(["LICENSE"]) is False and P.ci_frontend_lane([]) is False
    p = P.plan(["deploy/orwell-backup.sh"], 8)
    assert p["frontend"] and "not browser" in _flat(p["steps"][0])


def test_an_unrunnable_path_filter_runs_the_lane(monkeypatch):
    monkeypatch.setattr(P, "ROOT", "/nonexistent-root-for-the-test")
    assert P.ci_frontend_lane(["LICENSE"]) is True


def test_a_git_error_is_never_an_empty_change(monkeypatch, capsys):
    def boom(base):
        raise P.GitError("git merge-base failed")
    monkeypatch.setattr(P, "changed_files", boom)
    assert P.main(["--base", "no-such-ref"]) == 2
    assert "nothing is claimed green" in capsys.readouterr().out
    assert P.main(["--changed", "frontend/app.py"]) == 0   # an explicit list never asks git


def test_a_changed_shared_helper_or_conftest_picks_the_browser_files_that_use_it(monkeypatch):
    fake = {"test_role_a_browser.py": "sync_playwright\nfrom _role_turn_driver import drive\n",
            "test_role_b_browser.py": "sync_playwright  # no helper\n"}
    monkeypatch.setattr(P, "browser_files", lambda: fake)
    assert P.plan(["frontend/tests/_role_turn_driver.py"], 8, lane=YES)["browser"] == ["test_role_a_browser.py"]
    assert P.plan(["frontend/tests/conftest.py"], 8, lane=YES)["browser"] == sorted(fake)
    assert P.plan(["frontend/app.py"], 8, all_browser=True, lane=YES)["browser"] == sorted(fake)


def test_a_page_change_is_flagged_as_partial_browser_coverage(monkeypatch, capsys):
    monkeypatch.setattr(P, "browser_files", lambda: {"test_role_a_browser.py": "sync_playwright", "test_role_b_browser.py": "sync_playwright"})
    assert P.plan(["frontend/static/js/roleWidget.js"], 8, lane=YES)["uiChanged"]
    assert not P.plan(["frontend/src/role_module.py"], 8, lane=YES)["uiChanged"]
    P.main(["--changed", "frontend/static/js/roleWidget.js"])
    assert "--all-browser" in capsys.readouterr().out


def test_steps_run_under_the_interpreter_that_runs_the_script():
    import sys
    for step in P.plan(["frontend/app.py", "scripts/live-run/l3_read.py"], 8, lane=YES)["steps"]:
        assert step[0] == sys.executable


def test_any_front_end_change_runs_the_whole_non_browser_lane_never_a_subset():
    p = P.plan(["frontend/src/orwell_accuracy_report.py"], 8)
    first = p["steps"][0]
    assert first[first.index("pytest") + 1] == "tests/" and "not browser" in first and "-n" in first and first[first.index("-n") + 1] == "8"
    assert all(a.startswith("-") or a in ("tests/", "not browser", "8", "no:cacheprovider", "pytest") for a in first[1:])


def test_a_changed_browser_test_and_the_browser_tests_naming_a_changed_file_are_picked(monkeypatch):
    fake = {"test_role_a_browser.py": "from playwright.sync_api import sync_playwright\nimport src.orwell_widget\n",
            "test_role_b_browser.py": "sync_playwright  # static/js/orwellPanel.js is driven here\n",
            "test_role_c_browser.py": "sync_playwright  # nothing changed here\n"}
    monkeypatch.setattr(P, "browser_files", lambda: fake)
    p = P.plan(["frontend/src/orwell_widget.py", "frontend/static/js/orwellPanel.js"], 8, lane=YES)
    assert p["browser"] == ["test_role_a_browser.py", "test_role_b_browser.py"]
    br = next(st for st in p["steps"] if "loadgroup" in st)
    assert "tests/test_role_a_browser.py" in br and br[br.index("-n") + 1] == "3" and "loadgroup" in br and "--reruns" in br
    p = P.plan(["frontend/tests/test_role_c_browser.py"], 8, lane=YES)
    assert p["browser"] == ["test_role_c_browser.py"]


def test_a_short_file_name_does_not_pull_in_every_browser_file(monkeypatch):
    monkeypatch.setattr(P, "browser_files", lambda: {"test_role_a_browser.py": "sync_playwright app ui"})
    assert P._needles("frontend/ui.py") == ["ui.py"] and P.plan(["frontend/ui.py"], 8, lane=YES)["browser"] == []


def test_the_harness_lanes_ci_runs_on_shard_one_run_when_touched():
    p = P.plan(["scripts/live-run/l3_read.py"], 8, lane=NO)
    assert p["harness"] == ["../scripts/live-run"] and not p["frontend"] and len(p["steps"]) == 1
    p = P.plan(["frontend/gateway/server.py"], 8, lane=YES)
    assert "gateway/tests" in p["harness"]


def test_the_non_browser_step_matches_ci_fe_unit():
    """The marker and the per-test timeout are the ones CI's fe-unit uses, so a test that would fail or hang there fails here too."""
    ci = open(CI, encoding="utf-8").read()
    run = re.search(r'run: cd frontend && python3 -m pytest tests/ (-m "not browser"[^\n]*)', ci).group(1)
    step = _flat(P.plan(["frontend/app.py"], 8)["steps"][0])
    assert "-m not browser" in step and '-m "not browser"' in run
    assert re.search(r"--timeout=(\d+)", run).group(1) == re.search(r"--timeout=(\d+)", step).group(1)


def test_the_real_tree_has_browser_files_and_the_estimate_is_reported():
    br = P.browser_files()
    assert len(br) > 50 and all(n.startswith("test_") for n in br)
    p = P.plan(["frontend/app.py"], 8)
    assert isinstance(p["estimateMin"], float) and p["browserAll"] == len(br)


def test_temp_files_go_to_shm_only_with_room(monkeypatch, tmp_path):
    """ORW-1763: the runner's disk fsync made 0.02 s tests take minutes; TMPDIR goes to /dev/shm when it has room, never when it is missing or nearly full."""
    monkeypatch.setattr(P, "SHM", str(tmp_path))
    monkeypatch.setattr(P, "SHM_MIN_FREE", 0)
    d = P.temp_dir()
    assert d and d.startswith(str(tmp_path)) and os.path.isdir(d)
    monkeypatch.setattr(P, "SHM_MIN_FREE", 1 << 60)
    assert P.temp_dir() is None
    monkeypatch.setattr(P, "SHM", str(tmp_path / "absent"))
    monkeypatch.setattr(P, "SHM_MIN_FREE", 0)
    assert P.temp_dir() is None


def test_changed_paths_can_be_given_where_there_is_no_git(capsys):
    assert P.main(["--changed", "LICENSE"]) == 0
    assert "nothing to run" in capsys.readouterr().out
    assert P.main(["--changed", "frontend/app.py"]) == 0
    assert "not browser" in capsys.readouterr().out


def test_a_loop_lag_measure_runs_alone_after_the_parallel_lane():
    """12-20: a loop-lag test gave a false red at -n 8 on a loaded box (CI stayed green); it leaves the parallel lane and runs by itself next."""
    p = P.plan(["frontend/src/orwell_accuracy_report.py"], 8, lane=YES)
    lane = next(st for st in p["steps"] if "-n" in st and "not browser" in st)
    alone = next(st for st in p["steps"] if st is not lane and P.LOAD_SENSITIVE[0] in st)
    assert p["steps"].index(alone) == p["steps"].index(lane) + 1
    for t in P.LOAD_SENSITIVE:
        assert "--ignore=" + t in lane and t in alone
        assert os.path.exists(os.path.join(P.FE, t)), t
    assert "-n" not in alone and "not browser" in alone
