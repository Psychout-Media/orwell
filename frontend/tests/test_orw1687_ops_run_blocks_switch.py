"""ORW-1687: an in-place update's switch waits for a triggered ops run. The standby's startup marks a `running` result interrupted and the retiring front end drops the task, so a run begun just before a deploy ended 'interrupted' with no blocks."""
import json
import os
import importlib.util
import sys
from pathlib import Path
import time

from src import ops_run_status as ors

import pytest

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"


@pytest.fixture()
def orwell_switch():
    sys.path.insert(0, str(DEPLOY))   # the module imports its sibling files; a normalised path (ORW-1511), removed afterwards
    spec = importlib.util.spec_from_file_location("orwell_switch_1687", DEPLOY / "orwell_switch.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    yield mod
    sys.path.remove(str(DEPLOY))


def test_a_running_result_counts_and_a_finished_one_does_not(tmp_path):
    ors.started(str(tmp_path), "a-result.json")
    (tmp_path / "b-result.json").write_text(json.dumps({"correct": 1, "finishedAt": "x"}))
    assert ors.running_count(str(tmp_path)) == 1
    (tmp_path / "a-result.json").write_text(json.dumps({"correct": 2}))
    assert ors.running_count(str(tmp_path)) == 0


def test_a_dead_runs_stale_running_result_does_not_hold_a_deploy(tmp_path):
    ors.started(str(tmp_path), "a-result.json")
    assert ors.running_count(str(tmp_path), now=time.time() + ors.RUNNING_MAX_AGE_S + 60) == 0


def test_missing_ops_dir_counts_zero(tmp_path):
    assert ors.running_count(str(tmp_path / "nope")) == 0


def test_the_switch_is_not_quiet_while_a_run_counts_as_a_job(tmp_path, orwell_switch):
    ors.started(str(tmp_path), "a-result.json")
    busy = {"turnsInFlight": 0, "jobs": ors.running_count(str(tmp_path)), "castActivityAgeS": None}
    assert orwell_switch.quiet(busy, 60) is False
    ors.mark_interrupted(str(tmp_path), "a-result.json")
    assert orwell_switch.quiet({**busy, "jobs": ors.running_count(str(tmp_path))}, 60) is True


def test_fe_state_adds_ops_runs_to_jobs():
    src = open(os.path.join(os.path.dirname(__file__), "..", "routes", "admin_health_routes.py"), encoding="utf-8").read()
    assert 'ops_run_status.running_count(_ops_dir())' in src
