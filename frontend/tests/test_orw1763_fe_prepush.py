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


def test_no_front_end_change_runs_nothing():
    p = P.plan(["src/engine/liveSeason.ts"], 8)
    assert p["steps"] == [] and p["browser"] == []


def test_any_front_end_change_runs_the_whole_non_browser_lane_never_a_subset():
    p = P.plan(["frontend/src/orwell_accuracy_report.py"], 8)
    first = p["steps"][0]
    assert first[first.index("pytest") + 1] == "tests/" and "not browser" in first and "-n" in first and first[first.index("-n") + 1] == "8"
    assert all(a.startswith("-") or a in ("tests/", "not browser", "8", "no:cacheprovider", "python3", "pytest") for a in first[2:])


def test_a_changed_browser_test_and_the_browser_tests_naming_a_changed_file_are_picked(monkeypatch):
    fake = {"test_role_a_browser.py": "from playwright.sync_api import sync_playwright\nimport src.orwell_widget\n",
            "test_role_b_browser.py": "sync_playwright  # static/js/orwellPanel.js is driven here\n",
            "test_role_c_browser.py": "sync_playwright  # nothing changed here\n"}
    monkeypatch.setattr(P, "browser_files", lambda: fake)
    p = P.plan(["frontend/src/orwell_widget.py", "frontend/static/js/orwellPanel.js"], 8)
    assert p["browser"] == ["test_role_a_browser.py", "test_role_b_browser.py"]
    br = p["steps"][1]
    assert "tests/test_role_a_browser.py" in br and br[br.index("-n") + 1] == "3" and "loadgroup" in br and "--reruns" in br
    p = P.plan(["frontend/tests/test_role_c_browser.py"], 8)
    assert p["browser"] == ["test_role_c_browser.py"]


def test_a_short_file_name_does_not_pull_in_every_browser_file(monkeypatch):
    monkeypatch.setattr(P, "browser_files", lambda: {"test_role_a_browser.py": "sync_playwright app ui"})
    assert P._needles("frontend/ui.py") == ["ui.py"] and P.plan(["frontend/ui.py"], 8)["browser"] == []


def test_the_harness_lanes_ci_runs_on_shard_one_run_when_touched():
    p = P.plan(["scripts/live-run/l3_read.py"], 8)
    assert p["harness"] == ["../scripts/live-run"] and not p["frontend"] and len(p["steps"]) == 1
    p = P.plan(["frontend/gateway/server.py"], 8)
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
    assert P.main(["--changed", "src/engine/liveSeason.ts"]) == 0
    assert "no front-end change" in capsys.readouterr().out
    assert P.main(["--changed", "frontend/app.py"]) == 0
    assert "not browser" in capsys.readouterr().out
