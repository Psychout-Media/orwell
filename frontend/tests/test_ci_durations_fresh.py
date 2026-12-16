"""The fast checks warn (never fail) when the CI shard tables are older than a week, and the refresh scripts stamp them."""
import datetime
import importlib.util
import os

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_spec = importlib.util.spec_from_file_location("check_durations_fresh", os.path.join(HERE, "ci", "check_durations_fresh.py"))
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)


def test_a_stamp_older_than_a_week_warns_and_a_fresh_one_does_not(capsys):
    stamp = datetime.date.fromisoformat(__import__("json").load(open(os.path.join(HERE, "ci", "durations-stamp.json")))["refreshedAt"])
    assert mod.main(stamp + datetime.timedelta(days=3)) == 0 and "::warning::" not in capsys.readouterr().out
    assert mod.main(stamp + datetime.timedelta(days=9)) == 0 and "::warning::" in capsys.readouterr().out  # a warning, never a failure


def test_both_refresh_scripts_write_the_stamp():
    for name in ("refresh-test-durations.mjs", "refresh-bdd-durations.mjs"):
        assert "durations-stamp.json" in open(os.path.join(HERE, "ci", name), encoding="utf-8").read(), name


def test_fast_checks_runs_the_freshness_check():
    assert "ci/check_durations_fresh.py" in open(os.path.join(HERE, "ci", "fast-checks.sh"), encoding="utf-8").read()
