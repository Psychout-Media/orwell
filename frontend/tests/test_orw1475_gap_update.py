"""ORW-1475 (Kevin 12-04): the GAP update. In a running game the swap goes between turns at once: no "quiet for N minutes" condition.
The only thing that defers it is a cast being written right now, and a cast is never cut or restarted by an update.
The helpers run in bash with a faked clock; nothing touches an install."""
import os
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / "deploy" / "orwell-live-game.sh"
UPDATE = (ROOT / "deploy" / "orwell-update.sh").read_text()
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash required")


def bash(script, env=None):
    full = dict(os.environ)
    full.update(env or {})
    return subprocess.run(["bash", "-c", f"set -uo pipefail; . '{LIB}'; {script}"], capture_output=True, text=True, timeout=60, env=full)


def _db(tmp_path):
    d = tmp_path / "fe"
    d.mkdir(exist_ok=True)
    return d / "app.db"


def _marker(tmp_path, age_s):
    m = _db(tmp_path).parent / "cast-activity"
    m.write_text("")
    t = os.path.getmtime(m) - age_s
    os.utime(m, (t, t))
    return m


def _in_progress(tmp_path, env=None):
    return bash(f"update_cast_in_progress '{_db(tmp_path)}' && echo YES || echo NO", env).stdout.strip()


def test_a_fresh_cast_marker_means_a_cast_is_in_progress_an_old_or_missing_one_does_not(tmp_path):
    assert _in_progress(tmp_path) == "NO"                      # no marker at all: no cast
    _marker(tmp_path, 5)
    assert _in_progress(tmp_path) == "YES"
    _marker(tmp_path, 119)
    assert _in_progress(tmp_path) == "YES"
    _marker(tmp_path, 125)                                      # two minutes of silence: the work touches it at least every 20 s
    assert _in_progress(tmp_path) == "NO"
    _marker(tmp_path, 125)
    assert _in_progress(tmp_path, {"ORWELL_UPDATE_CAST_ACTIVE_SECONDS": "300"}) == "YES"   # the window is tunable


def test_a_symlinked_or_unreadable_marker_is_no_cast(tmp_path):
    real = tmp_path / "real"
    real.write_text("")
    d = _db(tmp_path).parent
    (d / "cast-activity").symlink_to(real)
    assert _in_progress(tmp_path) == "NO"


LOOP = textwrap.dedent("""
    T=1000000
    export ORWELL_RUN_DIR='{run}'
    _update_defer_now() {{ echo $T; }}
    _update_defer_sleep() {{ T=$((T + $1)); {on_sleep}; }}
    update_cast_in_progress() {{ [[ "${{CAST:-0}}" == 1 ]]; }}
    CAST={cast}; rc=0
    update_wait_for_no_cast '{db}' '{ops}' '' || rc=$?
    echo "RC=$rc WAITED=$((T - 1000000)) DEFERRED=${{UPDATE_WAIT_DEFERRED:-?}}"
""")


def _loop(tmp_path, cast, on_sleep=":"):
    ops = tmp_path / "ops"
    ops.mkdir(exist_ok=True)
    r = bash(LOOP.format(run=tmp_path / "run", cast=cast, on_sleep=on_sleep, db=_db(tmp_path), ops=ops), {"ORWELL_UPDATE_ROOT_CONF": str(tmp_path / "none.conf")})
    return r.stdout + r.stderr


def test_no_cast_means_the_update_goes_at_once_with_no_idle_wait(tmp_path):
    # A player chatting a moment ago does not matter: only a cast defers the gap update.
    out = _loop(tmp_path, cast=0)
    assert "RC=0 WAITED=0 DEFERRED=0" in out
    assert "no cast in progress: updating at once" in out


def test_a_cast_in_progress_defers_the_update_until_it_finishes_and_is_never_cut(tmp_path):
    out = _loop(tmp_path, cast=1, on_sleep='[[ $T -ge 1000180 ]] && CAST=0 || true')   # the cast ends after 180 s
    assert "RC=0" in out and "DEFERRED=1" in out
    assert "WAITED=180" in out or "WAITED=240" in out   # it waited, polling, until the cast was over; it never proceeded while the cast ran
    assert "a cast is in progress: waiting" in out and "the cast finished" in out


def test_past_the_maximum_a_cast_still_is_not_cut_it_only_alerts(tmp_path):
    # 240 min max: with the cast alive for 5 hours the run is still waiting (it returns only once the cast is over) and has alerted
    out = _loop(tmp_path, cast=1, on_sleep='[[ $T -ge $((1000000 + 5*3600)) ]] && CAST=0 || true')
    assert "ALERT: update OVERDUE" in out and "NOT restarting it" in out
    assert "RC=0" in out and "the cast finished" in out


def test_a_deferred_gap_run_that_a_later_run_overtook_exits_with_10(tmp_path):
    out = _loop(tmp_path, cast=1, on_sleep="update_run_supersede")
    assert "RC=10" in out and "superseded" in out


# ── the updater's wiring ────────────────────────────────────────────────────
def test_gap_flag_and_env_are_parsed_and_forwarded_over_the_host_bridge():
    assert re.search(r"--gap\)\s+GAP=1", UPDATE)
    assert 'GAP=0; [[ "${ORWELL_UPDATE_GAP:-}" == "1" ]] && GAP=1' in UPDATE
    assert '--gap"' in UPDATE and "ORWELL_UPDATE_CAST_ACTIVE_SECONDS" in UPDATE   # forwarded with the other tunables


def test_gap_mode_replaces_the_idle_wait_with_the_cast_wait_inside_the_one_wait_call():
    lib = LIB.read_text()
    body = lib[lib.index("update_wait_for_idle_game() {"):]
    head = body[:body.index("thr=\"$(update_defer_setting")]
    assert 'if [[ "${GAP:-0}" == "1" && "$force" != "1" ]]; then update_wait_for_no_cast' in head   # the cast wait comes first, before any idle-minutes reading
    assert "update_wait_for_idle_game \"$(update_fe_db_path" in UPDATE and UPDATE.count("update_wait_for_no_cast") == 0   # the updater still makes the one call


def test_the_restart_waits_out_a_cast_before_holding_turns_and_rechecks_after_the_hold():
    i_wait = UPDATE.index("a cast started while this update was built")
    i_hold = UPDATE.index('update_turn_hold_begin "$__hold" || true')
    i_recheck = UPDATE.index("a cast started as the swap began")
    i_turn = UPDATE.index('update_wait_for_no_turn "${INFLIGHT_DIR')
    assert i_wait < i_hold < i_recheck < i_turn   # wait (players not held) -> hold -> recheck (release and wait if one began) -> wait for the turn in flight -> restart
    recheck = UPDATE[i_recheck - 200:i_recheck + 400]
    assert "update_turn_hold_end" in recheck and "update_turn_hold_begin" in recheck
