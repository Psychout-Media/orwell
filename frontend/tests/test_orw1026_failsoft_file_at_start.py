"""ORW-1026: the swallowed-failure counts file exists from app start, at the path the doctor reads.

A dev read found no failsoft.json and no "[failsoft]" journal line in 7 days, and the doctor printed "none recorded" for a missing file, so it could not tell
"nothing failed" from "the app cannot write there". The front end now creates the file (no sites) at start without touching an existing one, and the doctor
calls a missing file a write problem.
"""
import json
import os
import re
import subprocess

import pytest

from src import failsoft_counter as fc

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_DOCTOR = os.path.join(_ROOT, "deploy", "orwell-doctor.sh")


def _doctor_check(env):
    src = open(_DOCTOR, encoding="utf-8").read()
    fn = re.search(r"^swallowed_failures_check\(\) \{.*?^\}", src, re.S | re.M).group(0)
    script = 'info() { echo "INFO $*"; }\nwarn() { echo "WARN $*"; }\nAPP_DIR=/x\n' + fn + "\nswallowed_failures_check\n"
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=dict(os.environ, **env), timeout=30)
    assert r.returncode == 0, r.stderr
    return r.stdout


@pytest.fixture
def counts(tmp_path, monkeypatch):
    path = tmp_path / "failsoft.json"
    monkeypatch.setenv("ORWELL_FAILSOFT_FILE", str(path))
    fc.reset_for_tests()
    yield path
    fc.reset_for_tests()


def test_start_creates_the_file_with_no_sites_and_the_doctor_reads_none(counts):
    assert not counts.exists()
    assert fc.ensure_file() is True
    data = json.loads(counts.read_text())
    assert data["sites"] == {} and isinstance(data["since"], int)
    out = _doctor_check({"ORWELL_FAILSOFT_FILE": str(counts)})
    assert "swallowed failures: none since" in out, out


def test_after_one_counted_failure_the_doctor_reads_it(counts):
    fc.ensure_file()
    fc.note("agent_loop:a_site:1", KeyError("x"))
    out = _doctor_check({"ORWELL_FAILSOFT_FILE": str(counts)})
    assert "1 at 1 places" in out and "agent_loop:a_site:1 1 (KeyError)" in out, out


def test_start_never_wipes_existing_counts(counts):
    # A standby front end starts beside the live one during an update: its start must not reset the live counts.
    counts.write_text(json.dumps({"since": 1, "sites": {"s:1": {"count": 4, "last_class": "ValueError"}}}))
    assert fc.ensure_file() is True
    assert json.loads(counts.read_text())["sites"]["s:1"]["count"] == 4


def test_no_folder_returns_false_and_never_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("ORWELL_FAILSOFT_FILE", str(tmp_path / "missing" / "failsoft.json"))
    assert fc.ensure_file() is False


def test_the_default_path_is_the_one_the_doctor_reads(monkeypatch):
    # No overrides (as in every deployment): <frontend>/data/failsoft.json, which on a box is ${APP_DIR}/frontend/data/failsoft.json.
    monkeypatch.delenv("ORWELL_FAILSOFT_FILE", raising=False)
    from src import constants
    if os.environ.get("ORWELL_DATA_DIR_FE"):
        pytest.skip("this process runs with a per-test data dir")
    assert os.path.normpath(fc.counts_path()) == os.path.normpath(os.path.join(_ROOT, "frontend", "data", "failsoft.json"))
    assert os.path.normpath(constants.DATA_DIR) == os.path.normpath(os.path.join(_ROOT, "frontend", "data"))
    assert '${APP_DIR}/frontend/data/failsoft.json' in open(_DOCTOR, encoding="utf-8").read()


def test_app_start_creates_the_file():
    src = open(os.path.join(_ROOT, "frontend", "app.py"), encoding="utf-8").read()
    start = re.search(r"^async def _startup_event\(\):.*?(?=^async def |^def )", src, re.S | re.M).group(0)
    assert "ensure_file" in start
