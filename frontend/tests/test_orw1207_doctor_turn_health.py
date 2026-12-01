"""ORW-1207: the doctor names a failed orwell-* systemd unit and prints the last 20 game turns' health from the sync ledger (warn when more than half desynced).

Functions are cut out of deploy/orwell-doctor.sh and run in bash with a stub `systemctl` on PATH and a ledger fixture (invented rows)."""
import json
import os
import re
import subprocess
import textwrap

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DOCTOR = os.path.join(ROOT, "deploy", "orwell-doctor.sh")


def _fn(name: str) -> str:
    src = open(DOCTOR, encoding="utf-8").read()
    m = re.search(r"^" + name + r"\(\) \{.*?^\}\n", src, re.S | re.M)
    assert m, f"{name} is in the doctor"
    return m.group(0)


def _run(name: str, tmp_path, env_extra=None) -> str:
    script = textwrap.dedent('''
        info() { echo "info: $*"; }
        warn() { echo "warn: $*"; }
        ''') + _fn(name) + f"\n{name}\n"
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", **(env_extra or {}))
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env, timeout=30).stdout


def _turns(desynced: int, total: int, belts=None, tools=None):
    return [{"ts": i, "desyncDetected": i < desynced, "beltsFired": dict(belts or {}), "toolsCalled": list(tools or [])}
            for i in range(total)]


def _ledger(tmp_path, rows):
    p = tmp_path / "ledger.json"
    p.write_text(json.dumps({"someone": rows}))
    return {"ORWELL_SYNC_LEDGER": str(p)}


def test_six_of_eight_desynced_warns(tmp_path):
    out = _run("turn_health_check", tmp_path, _ledger(tmp_path, _turns(6, 8, {"ceremony-unvoiced-reground": 1, "forced-advance:stall": 1})))
    assert out.startswith("warn: turn health (last 20 game turns): desync 6,"), out
    assert "re-grounded 8" in out and "unvoiced beats 8" in out and "forced advances 8" in out and "no narrator tool call 8" in out


def test_few_desynced_is_info(tmp_path):
    out = _run("turn_health_check", tmp_path, _ledger(tmp_path, _turns(2, 8)))
    assert out.startswith("info: turn health (last 20 game turns): desync 2,"), out


def test_only_last_twenty_count(tmp_path):
    out = _run("turn_health_check", tmp_path, _ledger(tmp_path, _turns(0, 30)[:10] + [dict(r, ts=100 + i) for i, r in enumerate(_turns(20, 20))]))
    assert out.startswith("warn: turn health (last 20 game turns): desync 20,"), out


def test_missing_ledger_is_silent_info(tmp_path):
    out = _run("turn_health_check", tmp_path, {"ORWELL_SYNC_LEDGER": str(tmp_path / "none.json")})
    assert out.startswith("info: turn health: no sync ledger"), out


def _stub(tmp_path, listing: str):
    f = tmp_path / "systemctl"
    f.write_text("#!/bin/bash\ncat <<'EOF'\n" + listing + "EOF\n")
    f.chmod(0o755)


def test_failed_unit_warns_and_names_it(tmp_path):
    _stub(tmp_path, "orwell-ops-update.service loaded failed failed Update runner\n")
    out = _run("failed_units_check", tmp_path)
    assert out.startswith("warn:") and "orwell-ops-update.service" in out, out


def test_no_failed_unit_is_silent(tmp_path):
    _stub(tmp_path, "")
    assert _run("failed_units_check", tmp_path) == ""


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
