"""ORW-1145: the updater calls the standalone deploy-hold script (deploy/orwell-deploy-hold.sh); its hold gate is cut out of the script and run in bash.

ORW-179 retired the ORW-1173 internal token: nothing mints it, checks it or honours it any more (the ops scripts log in as an admin)."""
import os
import re
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / "deploy" / "orwell-deploy-hold.sh"
UPDATE = (ROOT / "deploy" / "orwell-update.sh").read_text()
DOCTOR = (ROOT / "deploy" / "orwell-doctor.sh").read_text()


def _gate(tmp_path, env=None):
    start = UPDATE.index("# ORW-1145: a dev live check holds the deploy")
    end = UPDATE.index("if [[ $ROLLBACK -eq 0 && $SET_TOKEN -eq 0 && $NO_RESTART -eq 0 ]] && type update_wait_for_idle_game")
    (tmp_path / "data").mkdir(exist_ok=True)
    script = f'source "{LIB}"; APP_DIR="{tmp_path}"; ROLLBACK=0; SET_TOKEN=0\n' + UPDATE[start:end] + "\necho PROCEEDED\n"
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30, env=dict(os.environ, **(env or {})))


def _hold(tmp_path, secs=600):
    f = tmp_path / "data" / ".deploy-hold"
    f.write_text(f"until={int(time.time() + secs)}\n")


def test_a_held_update_exits_zero_and_changes_nothing(tmp_path):
    _gate(tmp_path)
    _hold(tmp_path)
    r = _gate(tmp_path)
    assert r.returncode == 0 and "deploy HELD until" in r.stdout and "PROCEEDED" not in r.stdout


def test_no_hold_or_ignore_hold_lets_the_update_proceed(tmp_path):
    assert "PROCEEDED" in _gate(tmp_path).stdout
    _hold(tmp_path)
    assert "PROCEEDED" in _gate(tmp_path, {"ORWELL_UPDATE_IGNORE_HOLD": "1"}).stdout


def test_the_hold_check_runs_before_the_update_lock_and_rollback_skips_it():
    assert UPDATE.index("deploy HELD until") < UPDATE.index("acquire_update_lock\n")
    assert "$ROLLBACK -eq 0 && $SET_TOKEN -eq 0 && \"${ORWELL_UPDATE_IGNORE_HOLD:-0}\" != 1" in UPDATE
    assert "--ignore-hold" in UPDATE and "orwell-deploy-hold.sh" in UPDATE


def test_orw179_no_deploy_script_mints_or_checks_the_internal_token():
    install = (ROOT / "deploy" / "orwell-install.sh").read_text()
    assert not (ROOT / "deploy" / "ensure-internal-token.sh").exists()
    for src in (UPDATE, DOCTOR, install):
        assert "ensure-internal-token" not in src and "internal_token_check" not in src
    assert 'echo "ORWELL_INTERNAL_TOKEN=' not in install
