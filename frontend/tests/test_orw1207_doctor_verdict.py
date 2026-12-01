"""ORW-1207: the doctor's final verdict is computed from its checks (a failed orwell-* unit or mostly out-of-sync turns is never "healthy").

Kept in its own file so it merges cleanly beside the accuracy-line tests. Helpers are imported from the turn-health test file."""
import os
import subprocess
import textwrap

from test_orw1207_doctor_turn_health import _fn, _ledger, _stub, _turns


# The final verdict is computed from the checks (ORW-1207 acceptance): a failed unit or mostly-desynced turns is never "healthy".
def _verdict(tmp_path, fails=0, listing="", ledger=None):
    _stub(tmp_path, listing)
    env = dict(ledger or {"ORWELL_SYNC_LEDGER": str(tmp_path / "none.json")})
    script = textwrap.dedent('''
        info() { :; }
        warn() { :; }
        fails=%d
        ENGINE_SVC=e; FRONTEND_SVC=f; APP_DIR=/x
        DEGRADED_REASONS=()
        ''' % fails) + _fn("failed_units_check") + _fn("turn_health_check") + _fn("final_verdict") + \
        "\nfailed_units_check\nturn_health_check\nfinal_verdict\nexit $?\n"
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                       env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", **env), timeout=30)
    return r.returncode, r.stdout


def test_clean_state_is_healthy_exit_zero(tmp_path):
    rc, out = _verdict(tmp_path)
    assert rc == 0 and "VERDICT: healthy." in out, out


def test_failed_unit_is_not_healthy_and_exits_nonzero(tmp_path):
    rc, out = _verdict(tmp_path, listing="orwell-ops-update.service loaded failed failed Update runner\n")
    assert rc != 0 and "VERDICT: healthy" not in out and "VERDICT: degraded" in out, out
    assert "orwell-ops-update.service" in out.split("VERDICT")[1]


def test_mostly_desynced_turns_are_degraded(tmp_path):
    rc, out = _verdict(tmp_path, ledger=_ledger(tmp_path, _turns(6, 8)))
    assert rc != 0 and "VERDICT: degraded" in out and "6 of the last 8" in out, out


def test_both_reasons_each_get_a_line(tmp_path):
    rc, out = _verdict(tmp_path, listing="orwell-x.service loaded failed failed X\n", ledger=_ledger(tmp_path, _turns(6, 8)))
    assert out.count("  reason:") == 2, out


def test_few_desynced_stays_healthy(tmp_path):
    rc, out = _verdict(tmp_path, ledger=_ledger(tmp_path, _turns(2, 8)))
    assert rc == 0 and "VERDICT: healthy." in out, out
