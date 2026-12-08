"""ORW-1269 (TC-0.10) criterion 4: the nightly backup writes the season accuracy report files before it archives, and a report failure never fails the backup. Invented ids only."""
import json
import os
import shutil
import subprocess
import tarfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEPLOY = os.path.join(REPO, "deploy")
MODULE = os.path.join(REPO, "frontend", "src", "orwell_accuracy_report.py")


def _app(tmp_path, ledger_text):
    app = tmp_path / "app"
    (app / "data").mkdir(parents=True)
    (app / "frontend" / "data").mkdir(parents=True)
    (app / "frontend" / "src").mkdir(parents=True)
    shutil.copy(MODULE, app / "frontend" / "src" / "orwell_accuracy_report.py")
    if ledger_text is not None:
        (app / "frontend" / "data" / "orwell_sync_ledger.json").write_text(ledger_text)
    return app


def _backup(tmp_path, app, **env):
    dest = tmp_path / "dest"
    r = subprocess.run(["bash", os.path.join(DEPLOY, "orwell-backup.sh"), str(dest)],
                       env={**os.environ, "APP_DIR": str(app), **env}, capture_output=True, text=True, timeout=120)
    archives = list(dest.glob("orwell-backup-*.tar.gz"))
    assert r.returncode == 0, r.stderr
    assert len(archives) == 1
    with tarfile.open(archives[0]) as t:
        return r, t.getnames()


def test_the_report_files_are_written_before_the_archive_and_are_in_it(tmp_path):
    app = _app(tmp_path, json.dumps({"u1": [{"session": "s1", "turnId": "t1", "ts": 1000}, {"session": "s2", "turnId": "t2", "ts": 2000}]}))
    _, names = _backup(tmp_path, app)
    for season in ("s1", "s2"):
        saved = json.loads((app / "frontend" / "data" / "accuracy" / f"u1-{season}.json").read_text())
        assert saved["season"] == season and saved["report"]["turns"] == 1
        assert f"frontend/data/accuracy/u1-{season}.json" in names


def test_a_report_that_fails_or_hangs_never_fails_the_backup(tmp_path):
    app = _app(tmp_path, "not json")
    r, _ = _backup(tmp_path, app)
    assert "accuracy report files not written" in r.stderr
    hang = tmp_path / "hang"
    hang.write_text("#!/bin/sh\nexec sleep 30\n")
    hang.chmod(0o755)
    shutil.rmtree(tmp_path / "dest")
    r, _ = _backup(tmp_path, app, ORWELL_PYTHON=str(hang), ORWELL_ACCURACY_TIMEOUT_S="1")
    assert "exit 124" in r.stderr


def test_no_ledger_means_no_folder_and_no_warning(tmp_path):
    app = _app(tmp_path, None)
    r, _ = _backup(tmp_path, app)
    assert "accuracy" not in r.stderr and not (app / "frontend" / "data" / "accuracy").exists()


def test_the_script_runs_it_isolated_as_the_file_owner_and_the_unit_allows_the_folder():
    with open(os.path.join(DEPLOY, "orwell-backup.sh"), encoding="utf-8") as f:
        sh = f.read()
    assert '"$py" -I "$mod"' in sh and 'runuser -u "$owner"' in sh
    with open(os.path.join(DEPLOY, "systemd", "orwell-backup.service"), encoding="utf-8") as f:
        lines = [ln.strip() for ln in f if not ln.lstrip().startswith("#")]
    assert "ReadWritePaths=-/opt/orwell/frontend/data/accuracy" in lines
    made = [ln for ln in lines if ln.startswith("ExecStartPre=") and "frontend/data/accuracy" in ln]
    assert made and made[0].startswith("ExecStartPre=-+") and "runuser -u orwell -- mkdir" in made[0]
