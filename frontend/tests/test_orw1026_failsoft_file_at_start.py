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


def test_a_live_front_end_that_writes_first_keeps_its_counts(counts, monkeypatch):
    """Review 12-20: the standby's start must not overwrite counts the live front end wrote between the existence check and the create."""
    import tempfile as _tf
    real = _tf.mkstemp

    def racing_mkstemp(*a, **kw):
        counts.write_text(json.dumps({"since": 1, "sites": {"s:1": {"count": 2, "last_class": "KeyError"}}}))   # the live app writes now
        return real(*a, **kw)
    monkeypatch.setattr(fc.tempfile, "mkstemp", racing_mkstemp)
    assert fc.ensure_file() is True
    assert json.loads(counts.read_text())["sites"]["s:1"]["count"] == 2
    assert [p.name for p in counts.parent.iterdir()] == ["failsoft.json"], "no temp file is left behind"


def test_start_and_writes_use_their_own_temp_files(counts):
    fc.ensure_file()
    fc.note("agent_loop:a_site:2", ValueError("x"))
    fc.note("agent_loop:a_site:2", ValueError("x"))
    assert [p.name for p in counts.parent.iterdir()] == ["failsoft.json"]
    assert 'f"{path}.{os.getpid()}.tmp"' not in open(fc.__file__, encoding="utf-8").read(), "a pid-only temp name is shared by every thread"


def test_the_doctor_reads_the_front_end_data_dir_from_the_service_env(tmp_path, monkeypatch):
    """Review 12-20: a box whose data/.env sets ORWELL_DATA_DIR_FE writes the counts there; the doctor must look there, not call it a write problem."""
    data = tmp_path / "fe-data"
    data.mkdir()
    (data / "failsoft.json").write_text(json.dumps({"since": 1, "sites": {}}))
    env_file = tmp_path / ".env"
    env_file.write_text('ORWELL_DATA_DIR_FE="%s"\n' % data)
    monkeypatch.delenv("ORWELL_FAILSOFT_FILE", raising=False)
    monkeypatch.delenv("ORWELL_DATA_DIR_FE", raising=False)
    out = _doctor_check({"ENV_FILE": str(env_file)})
    assert "swallowed failures: none since" in out, out
    out = _doctor_check({"ENV_FILE": str(tmp_path / "absent.env")})
    assert "no counts file" in out, out


def test_the_counts_file_is_readable_by_others_and_start_works_without_hard_links(counts, monkeypatch):
    """Self-review 12-20: mkstemp makes 0600 (the doctor run by another user could not read it); a filesystem that refuses link(2) still gets the file."""
    import stat
    def no_link(*a, **k):
        raise PermissionError(1, "Operation not permitted")
    monkeypatch.setattr(fc.os, "link", no_link)
    assert fc.ensure_file() is True and json.loads(counts.read_text())["sites"] == {}
    assert stat.S_IMODE(counts.stat().st_mode) == 0o644
    fc.note("agent_loop:a_site:3", ValueError("x"))
    assert stat.S_IMODE(counts.stat().st_mode) == 0o644
    assert [p.name for p in counts.parent.iterdir()] == ["failsoft.json"]


def test_the_doctor_reads_the_service_env_file_over_its_own_shell(tmp_path, monkeypatch):
    data = tmp_path / "fe-data"
    data.mkdir()
    (data / "failsoft.json").write_text(json.dumps({"since": 1, "sites": {}}))
    env_file = tmp_path / ".env"
    env_file.write_text("ORWELL_DATA_DIR_FE=%s\n" % data)
    monkeypatch.delenv("ORWELL_FAILSOFT_FILE", raising=False)
    out = _doctor_check({"ENV_FILE": str(env_file), "ORWELL_DATA_DIR_FE": str(tmp_path / "a-shell-only-dir")})
    assert "swallowed failures: none since" in out, out


def test_the_mode_holds_under_a_strict_umask_and_an_old_0600_file_is_opened_up(counts, monkeypatch):
    """Self-review 12-20: the service runs with UMask=0077; the exclusive-create fallback and a file an earlier build left 0600 both end 0644."""
    import stat
    old = os.umask(0o077)
    try:
        monkeypatch.setattr(fc.os, "link", lambda *a, **k: (_ for _ in ()).throw(PermissionError(1, "no links")))
        assert fc.ensure_file() is True and stat.S_IMODE(counts.stat().st_mode) == 0o644
        os.chmod(counts, 0o600)
        assert fc.ensure_file() is True and stat.S_IMODE(counts.stat().st_mode) == 0o644
    finally:
        os.umask(old)
