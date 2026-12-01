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
        fail() { fails=$((fails + 1)); }
        fails=%d
        ENGINE_SVC=orwell-engine; FRONTEND_SVC=orwell-frontend; APP_DIR=/x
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


# ── repair review: core vs auxiliary units, and the verdict after a repair ──

def test_failed_core_service_is_still_broken(tmp_path):
    rc, out = _verdict(tmp_path, listing="orwell-engine.service loaded failed failed Engine\n")
    assert rc != 0 and "VERDICT: still broken" in out, out


def test_failed_auxiliary_unit_alone_is_degraded_and_named(tmp_path):
    rc, out = _verdict(tmp_path, listing="orwell-ops-update.service loaded failed failed Update runner\n")
    assert "VERDICT: degraded" in out and "  reason: auxiliary unit failed: orwell-ops-update.service" in out, out


def test_after_a_successful_restart_the_verdict_is_built_from_the_new_state(tmp_path):
    flag = tmp_path / "restarted"
    sc = tmp_path / "systemctl"
    sc.write_text("#!/bin/bash\n[ -e %s ] && exit 0\necho 'orwell-engine.service loaded failed failed Engine'\n" % flag)
    sc.chmod(0o755)
    script = textwrap.dedent('''
        info() { :; }
        warn() { :; }
        fail() { fails=$((fails + 1)); }
        fails=0; ENGINE_SVC=orwell-engine; FRONTEND_SVC=orwell-frontend; APP_DIR=/x
        DEGRADED_REASONS=()
        export ORWELL_SYNC_LEDGER=/nonexistent
        ''') + _fn("failed_units_check") + _fn("turn_health_check") + _fn("recheck_after_repair") + _fn("final_verdict") + (
        "\nfailed_units_check\nfails=0\ntouch %s\nrecheck_after_repair >/dev/null\nfinal_verdict\nexit $?\n" % flag)
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                       env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}"), timeout=30)
    assert r.returncode == 0 and "VERDICT: healthy." in r.stdout, r.stdout


def test_stale_reasons_are_dropped_by_the_recheck(tmp_path):
    _stub(tmp_path, "")
    script = textwrap.dedent('''
        info() { :; }
        warn() { :; }
        fail() { :; }
        ENGINE_SVC=orwell-engine; FRONTEND_SVC=orwell-frontend
        DEGRADED_REASONS=("auxiliary unit failed: gone.service")
        export ORWELL_SYNC_LEDGER=/nonexistent
        ''') + _fn("failed_units_check") + _fn("turn_health_check") + _fn("recheck_after_repair") + "\nrecheck_after_repair >/dev/null\necho \"${#DEGRADED_REASONS[@]}\"\n"
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                       env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}"), timeout=30)
    assert r.stdout.strip() == "0", r.stdout


# deploy/orwell-fresh-start.sh: a healthy verdict passes; degraded with only auxiliary reasons passes with a warning; anything else fails.
def _aux_only(doc):
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "deploy", "orwell-fresh-start.sh"), encoding="utf-8").read()
    import re
    fn = re.search(r"^doctor_degraded_only_aux\(\) \{.*?^\}\n", src, re.S | re.M).group(0)
    return subprocess.run(["bash", "-c", fn + '\ndoctor_degraded_only_aux "$1"', "x", doc]).returncode == 0


def test_fresh_start_accepts_degraded_with_only_auxiliary_reasons():
    assert _aux_only("VERDICT: degraded (1 reason(s) below; nothing is failing hard).\n  reason: auxiliary unit failed: orwell-ops-update.service\n")


def test_fresh_start_rejects_a_mixed_or_core_or_broken_verdict():
    assert not _aux_only("VERDICT: degraded (2 reason(s) below; nothing is failing hard).\n  reason: auxiliary unit failed: a.service\n  reason: turn health: 6 of the last 8 game turns out of sync (more than half)\n")
    assert not _aux_only("VERDICT: still broken (1 failing check(s) — journals above).\n  reason: auxiliary unit failed: a.service\n")
    assert not _aux_only("VERDICT: healthy.\n")
    assert not _aux_only("")
