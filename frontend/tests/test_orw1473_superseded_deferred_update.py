"""ORW-1473: a deferred update that a newer update overtook exits without touching anything.

The 12-04 order, replayed against a throwaway git origin: defer A (a hand-pinned older commit), a newer B deploys and restarts the services,
A wakes. It used to treat "prod is on a different commit than my pin" as "not finished" and ran its whole update for A: prod moved back and the
services restarted a second time. Now a deployed commit that IS the pin or CONTAINS it means the work is done: no checkout, no restart, and the
log names the commit that superseded it. An update also never moves prod to an ancestor of what is deployed unless it is an explicit --rollback.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
UPDATE = (ROOT / "deploy" / "orwell-update.sh").read_text()
LIB = (ROOT / "deploy" / "orwell-live-game.sh")
pytestmark = pytest.mark.skipif(shutil.which("bash") is None or shutil.which("git") is None, reason="needs bash and git")


def _fn(name):
    return re.search(rf"^{name}\(\) \{{.*?^\}}\n", UPDATE, re.S | re.M).group(0)


FUNCS = "\n".join(_fn(n) for n in ("fetch_target", "update_target_relation"))
UNDER_LOCK = re.search(r'^if \[\[ "\$\{__UD_WAITED:-0\}" == 1 && \$ROLLBACK.*?^fi\n(?=\n# ORW-1459)', UPDATE, re.S | re.M).group(0)
GUARD = re.search(r"^# ORW-1473: an update never moves prod to an ANCESTOR.*?^fi\n", UPDATE, re.S | re.M).group(0)


def _git(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *a], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def box(tmp_path):
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    _git(origin, "config", "uploadpack.allowReachableSHA1InWant", "true")
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    shas = []
    for i in range(4):   # c0 < c1 (A, the pin) < c2 (B, the newer deploy) < c3 (a later tip)
        (work / "f").write_text(str(i))
        _git(work, "add", "f"); _git(work, "commit", "-qm", f"c{i}")
        shas.append(_git(work, "rev-parse", "HEAD"))
    # a commit on a side branch, not an ancestor of anything on main
    _git(work, "checkout", "-q", "-b", "side", shas[0])
    (work / "g").write_text("side"); _git(work, "add", "g"); _git(work, "commit", "-qm", "side")
    side = _git(work, "rev-parse", "HEAD")
    _git(work, "checkout", "-q", "main")
    _git(work, "push", "-q", str(origin), "main", "side")
    run = tmp_path / "run"; run.mkdir()
    co = tmp_path / "co"
    return {"origin": origin, "co": co, "run": run, "shas": shas, "side": side, "tmp": tmp_path}


def _deploy(box, sha):
    """Put the install's checkout (shallow, as on prod) on `sha` and record that the services were restarted on it."""
    co = box["co"]
    if not co.exists():
        subprocess.run(["git", "init", "-q", str(co)], check=True)
        _git(co, "remote", "add", "origin", f"file://{box['origin']}")
    _git(co, "fetch", "-q", "--depth", "1", "origin", sha)
    _git(co, "reset", "-q", "--hard", sha)
    (box["run"] / "restarted-sha").write_text(sha + "\n")


def _run_block(box, block, ref, extra=""):
    script = f'''set -uo pipefail
. '{LIB}'
export ORWELL_RUN_DIR='{box["run"]}'
APP_DIR='{box["co"]}'; BRANCH=main; REF='{ref}'; SKIP_CI_GATE=1; TARGET=""; ROLLBACK=0; SET_TOKEN=0; NO_RESTART=0; __UD_WAITED=1; UPDATE_ARMED=1; PHASE=x
ops_progress_done() {{ :; }}
{FUNCS}
{extra}
{block}
echo "REACHED_PAST_BLOCK REF=$REF"'''
    p = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=120, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    return p.returncode, p.stdout + p.stderr


def test_replay_defer_a_deploy_newer_b_wake_a_changes_nothing(box):
    a, b = box["shas"][1], box["shas"][2]
    _deploy(box, b)                         # the newer run already deployed B and restarted
    rc, out = _run_block(box, UNDER_LOCK, ref=a)
    assert rc == 0, out
    assert "REACHED_PAST_BLOCK" not in out, "the superseded run must exit before the update proper"
    assert f"superseded by {b[:12]}" in out and a[:12] in out     # the log names the commit that superseded it
    assert _git(box["co"], "rev-parse", "HEAD") == b               # no checkout
    assert (box["run"] / "restarted-sha").read_text().strip() == b  # nothing restarted: the marker is untouched


def test_same_commit_already_deployed_is_still_a_noop(box):
    a = box["shas"][1]
    _deploy(box, a)
    rc, out = _run_block(box, UNDER_LOCK, ref=a)
    assert rc == 0 and "REACHED_PAST_BLOCK" not in out and "already at the requested ref" in out


def test_newer_checkout_not_yet_restarted_finishes_on_head_never_back(box):
    a, b = box["shas"][1], box["shas"][2]
    _deploy(box, b)
    (box["run"] / "restarted-sha").write_text(box["shas"][0] + "\n")   # the newer run died before its restart
    rc, out = _run_block(box, UNDER_LOCK, ref=a)
    assert rc == 0 and f"REF={b}" in out, out                          # carries on, but for the deployed commit, not its own older pin
    assert "never moving back" in out


def test_a_newer_pin_than_deployed_is_a_normal_update(box):
    a, c = box["shas"][1], box["shas"][3]
    _deploy(box, a)
    rc, out = _run_block(box, UNDER_LOCK, ref=c)
    assert rc == 0 and f"REF={c}" in out and "superseded" not in out


def test_a_diverged_pin_is_not_called_behind(box):
    b = box["shas"][2]
    _deploy(box, b)
    rc, out = _run_block(box, UNDER_LOCK, ref=box["side"])
    assert rc == 0 and f"REF={box['side']}" in out and "superseded" not in out


def test_relation_words(box):
    s = box["shas"]
    _deploy(box, s[2])
    def rel(t):
        _, out = _run_block(box, "", ref="", extra=f'echo "REL=$(update_target_relation {t})"')
        return re.search(r"REL=(\w+)", out).group(1)
    assert rel(s[2]) == "same"
    assert rel(s[1]) == "behind"
    assert rel(s[0]) == "behind"
    assert rel(s[3]) == "ahead"
    assert rel(box["side"]) == "unknown"


def _guard(box, ref, waited, allow=False):
    pre = "fetch_target >/dev/null 2>&1; " + ("export ORWELL_UPDATE_ALLOW_OLDER=1; " if allow else "")
    return _run_block(box, GUARD, ref=ref, extra=pre + f"__UD_WAITED={waited}; ")


def test_an_update_that_picks_an_ancestor_on_its_own_is_refused(box):
    a, b = box["shas"][1], box["shas"][2]
    _deploy(box, b)
    # the follow-main run (no pin) whose newest green commit is an ancestor of what is deployed
    script_pre = 'fetch_target() { git -C "$APP_DIR" fetch -q --depth 1 origin ' + a + '; TARGET="' + a + '"; }; fetch_target; '
    rc, out = _run_block(box, GUARD, ref="", extra=script_pre + "__UD_WAITED=0; ")
    assert rc == 1 and "refusing to move this install back" in out and "--rollback" in out
    assert _git(box["co"], "rev-parse", "HEAD") == b


def test_a_pinned_run_that_deferred_is_refused_when_it_would_go_back(box):
    a, b = box["shas"][1], box["shas"][2]
    _deploy(box, b)
    rc, out = _guard(box, a, waited=1)
    assert rc == 1 and "refusing to move this install back" in out


def test_an_explicit_immediate_pin_or_the_override_may_go_back_and_says_so(box):
    a, b = box["shas"][1], box["shas"][2]
    _deploy(box, b)
    rc, out = _guard(box, a, waited=0)      # a person pinned it just now: allowed (tests/test_orw229 pins an older commit on purpose), with a warning
    assert rc == 0 and "REACHED_PAST_BLOCK" in out and "moving this install BACK" in out
    rc, out = _guard(box, a, waited=1, allow=True)
    assert rc == 0 and "moving this install BACK" in out


def test_going_forward_is_never_flagged(box):
    a, c = box["shas"][1], box["shas"][3]
    _deploy(box, a)
    rc, out = _guard(box, c, waited=1)
    assert rc == 0 and "REACHED_PAST_BLOCK" in out and "BACK" not in out
