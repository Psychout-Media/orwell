"""ORW-1207: the doctor names a failed orwell-* systemd unit and prints the last 20 game turns' health from the sync ledger (warn when more than half desynced).

Functions are cut out of deploy/orwell-doctor.sh and run in bash with a stub `systemctl` on PATH and a ledger fixture (invented rows)."""
import json
import os
import re
import subprocess
import sys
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


def test_accuracy_report_line_from_a_ledger_with_known_counts(tmp_path):
    """ORW-1252: the doctor prints the season accuracy numbers from the ledger and the timing file."""
    rows = _turns(1, 4)
    rows[0]["sentencesCut"] = 3
    rows[1]["sentencesCut"] = 2
    rows[1]["counters"] = {"reply-redo": 1}
    rows[2]["counters"] = {"fallback-line:cutaway": 1}
    rows[2]["beltsFired"] = {"exit-unvoiced-reground": 1}
    env = _ledger(tmp_path, rows)
    t = tmp_path / "ttfw.jsonl"
    t.write_text("\n".join(json.dumps({"ttfw_ms": v}) for v in (4000, 8000, 6000)) + "\n")
    env["ORWELL_TTFW_FILE"] = str(t)
    env["APP_DIR"] = ROOT  # the doctor calls the report function in the app's own python
    env["ORWELL_PYTHON"] = sys.executable
    out = _run("accuracy_report_check", tmp_path, env)
    assert out.startswith("info: accuracy someone season - (4 turns): sentences cut 5 (in 2 replies; counted at "), out
    assert "out of sync 1, replies written twice 1, plain-line fallbacks 1, engine events not voiced 1" in out, out
    assert "median time to first word 6000ms" in out, out
